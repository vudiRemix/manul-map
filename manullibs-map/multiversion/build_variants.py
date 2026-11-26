"""
ManulLibs Map под все версии Minecraft 1.21.x из одного исходника (исходник — под 1.21.11).

Форк Conflux Map (родительская папка) собирается заранее, по jar на группу версий:
  gradle -PconfluxMaxVersion=1.21.11 :1.21.1:remapJar :1.21.3:remapJar :1.21.4:remapJar \
         :1.21.5:remapJar :1.21.8:remapJar :1.21.9:remapJar :1.21.11:remapJar :api:jar -x test
Скрипт для каждой группы: копия проекта в multiversion/work/<группа>, свои gradle.properties,
jar форка этой группы в локальный maven work/<группа>/libs/repo, патчи API (старые версии),
gradlew build. Результат: multiversion/dist/manullibs-map-<ver>+<группа>.jar и
multiversion/dist/repo (maven для ManulLibs: ru.manulcraft:manullibs-map:<ver>+<группа>).

Запуск: python multiversion/build_variants.py [группа ...]   (без аргументов — все)
"""
import json, os, re, shutil, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORK = os.path.dirname(ROOT)
MV = os.path.join(ROOT, 'multiversion')
WORK = os.path.join(MV, 'work')
DIST = os.path.join(MV, 'dist')

# группа (= папка versions/<группа> форка): (minecraft для компиляции, yarn, fabric-api, loader в depends,
#                                         диапазон minecraft, старые клавиши/экраны до 1.21.9)
TARGETS = {
    '1.21.1': ('1.21.1', '1.21.1+build.3', '0.116.14+1.21.1', '0.16.0', '>=1.21 <=1.21.1', True),
    '1.21.3': ('1.21.3', '1.21.3+build.2', '0.114.1+1.21.3', '0.16.8', '>=1.21.2 <=1.21.3', True),
    '1.21.4': ('1.21.4', '1.21.4+build.8', '0.119.4+1.21.4', '0.16.9', '~1.21.4', True),
    '1.21.5': ('1.21.5', '1.21.5+build.1', '0.128.2+1.21.5', '0.16.10', '~1.21.5', True),
    '1.21.8': ('1.21.8', '1.21.8+build.1', '0.136.1+1.21.8', '0.16.13', '>=1.21.6 <=1.21.8', True),
    '1.21.9': ('1.21.9', '1.21.9+build.1', '0.134.1+1.21.9', '0.17.0', '>=1.21.9 <=1.21.10', False),
    '1.21.11': ('1.21.11', '1.21.11+build.6', '0.141.5+1.21.11', '0.17.3', '~1.21.11', False),
}
LOADER_COMPILE = '0.17.3'


def rd(p):
    return open(p, encoding='utf-8').read()


def wr(p, s):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, 'w', encoding='utf-8', newline='\n').write(s)


def sub1(p, old, new):
    s = rd(p)
    assert s.count(old) == 1, (p, old[:80], s.count(old))
    wr(p, s.replace(old, new))


def fork_jar(group):
    libs = os.path.join(FORK, 'versions', group, 'build', 'libs')
    jars = [f for f in os.listdir(libs) if f.startswith('confluxmap-%s-' % group) and f.endswith('.jar')
            and 'sources' not in f and 'dev' not in f]
    assert len(jars) == 1, (group, jars)
    return os.path.join(libs, jars[0])


def put_maven(repo, artifact, version, jar):
    d = os.path.join(repo, 'ru', 'manulcraft', artifact, version)
    os.makedirs(d, exist_ok=True)
    shutil.copy(jar, os.path.join(d, '%s-%s.jar' % (artifact, version)))
    wr(os.path.join(d, '%s-%s.pom' % (artifact, version)),
       '<?xml version="1.0" encoding="UTF-8"?>\n<project xmlns="http://maven.apache.org/POM/4.0.0">\n'
       '  <modelVersion>4.0.0</modelVersion>\n  <groupId>ru.manulcraft</groupId>\n'
       '  <artifactId>%s</artifactId>\n  <version>%s</version>\n</project>\n' % (artifact, version))


def patch_legacy(w):
    """до 1.21.9: категория клавиш — строка, Screen.keyPressed(keyCode, scanCode, modifiers)."""
    kt = os.path.join(w, 'src/main/kotlin/ru/manulcraft/manullibs')
    sub1(os.path.join(kt, 'ManulLibsClient.kt'),
         'GLFW.GLFW_KEY_G,\n                KeyBinding.Category.create(Identifier.of("manullibs", "main")))',
         'GLFW.GLFW_KEY_G, "category.manullibs")')
    sc = os.path.join(kt, 'map/MarkNameScreen.kt')
    sub1(sc, 'import net.minecraft.client.input.KeyInput\n', '')
    sub1(sc, '''    override fun keyPressed(input: KeyInput): Boolean {
        if (input.key() == GLFW.GLFW_KEY_ENTER || input.key() == GLFW.GLFW_KEY_KP_ENTER) {
            finish()
            return true
        }
        return super.keyPressed(input)
    }''', '''    override fun keyPressed(keyCode: Int, scanCode: Int, modifiers: Int): Boolean {
        if (keyCode == GLFW.GLFW_KEY_ENTER || keyCode == GLFW.GLFW_KEY_KP_ENTER) {
            finish()
            return true
        }
        return super.keyPressed(keyCode, scanCode, modifiers)
    }''')


def build(group):
    mc, yarn, api, loader, rng, legacy = TARGETS[group]
    w = os.path.join(WORK, group)
    if os.path.exists(w):
        shutil.rmtree(w)
    shutil.copytree(ROOT, w, ignore=shutil.ignore_patterns('build', '.gradle', 'run', 'multiversion', '.kotlin', 'repo'))
    mod_version = re.search(r'(?m)^mod_version=(.*)$', rd(os.path.join(ROOT, 'gradle.properties'))).group(1).strip()
    fork_ver = '%s+%s' % (re.search(r'(?m)^version=(.*)$', rd(os.path.join(FORK, 'gradle.properties'))).group(1).strip()
                          + '-manul4', group)
    put_maven(os.path.join(w, 'libs', 'repo'), 'confluxmap-manul', fork_ver, fork_jar(group))
    p = os.path.join(w, 'gradle.properties')
    s = rd(p)
    for k, v in (('minecraft_version', mc), ('yarn_mappings', yarn), ('fabric_version', api),
                 ('loader_version', LOADER_COMPILE), ('conflux_map', 'ru.manulcraft:confluxmap-manul:' + fork_ver)):
        s = re.sub(r'(?m)^%s=.*$' % k, '%s=%s' % (k, v), s)
    wr(p, s)
    fm = os.path.join(w, 'src/main/resources/fabric.mod.json')
    d = json.loads(rd(fm))
    d['depends']['minecraft'] = rng
    d['depends']['fabricloader'] = '>=' + loader
    wr(fm, json.dumps(d, ensure_ascii=False, indent=2))
    # архив называется по группе, а не по версии компиляции
    sub1(os.path.join(w, 'build.gradle.kts'), 'archiveVersion.set("${project.version}+$minecraftVersion")',
         'archiveVersion.set("${project.version}+%s")' % group)
    if legacy:
        patch_legacy(w)
    gradlew = os.path.join(w, 'gradlew.bat' if os.name == 'nt' else 'gradlew')
    r = subprocess.run([gradlew, 'build', '-x', 'test', '--no-daemon', '-q'], cwd=w, capture_output=True,
                       text=True, encoding='utf-8', errors='replace')
    out = (r.stdout or '') + (r.stderr or '')
    if r.returncode != 0:
        errs = [l for l in out.splitlines() if l.startswith('e:') or 'error' in l.lower() or 'What went wrong' in l]
        print('[%s] FAIL\n%s' % (group, '\n'.join(errs[:40]) or out[-4000:]))
        return False
    libs = os.path.join(w, 'build', 'libs')
    jar = 'manullibs-map-%s+%s.jar' % (mod_version, group)
    os.makedirs(DIST, exist_ok=True)
    shutil.copy(os.path.join(libs, jar), os.path.join(DIST, jar))
    put_maven(os.path.join(DIST, 'repo'), 'manullibs-map', '%s+%s' % (mod_version, group), os.path.join(libs, jar))
    print('[%s] OK -> %s' % (group, jar))
    return True


if __name__ == '__main__':
    ids = sys.argv[1:] or list(TARGETS)
    ok = [build(i) for i in ids]
    sys.exit(0 if all(ok) else 1)
