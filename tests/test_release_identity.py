"""Keep installer identity aligned with the application delivered to users."""
from pathlib import Path
import re
import xml.etree.ElementTree as ET
from arena import __version__

ROOT=Path(__file__).resolve().parents[1]


def test_release_versions_and_installer_output_agree():
    project=ET.parse(ROOT/'desktop/EngineArena.csproj')
    assert project.find('.//Version').text==__version__
    setup=(ROOT/'installer/EngineArena.iss').read_text(encoding='utf-8')
    assert re.search(r'^AppVersion=(.+)$',setup,re.M)[1]==__version__
    filename=f'EngineArenaSetup-{__version__}-win-x64'
    assert f'OutputBaseFilename={filename}\n' in setup
    assert filename+'.exe' in (ROOT/'scripts/build-installer.ps1').read_text(encoding='utf-8')
    assert __version__ in (ROOT/'ui/index.html').read_text(encoding='utf-8')
    desktop=(ROOT/'desktop/Program.cs').read_text(encoding='utf-8')
    assert 'releaseVersion = typeof(Program).Assembly.GetName().Version!.ToString(3)' in desktop
    titles=re.findall(r'Title = L\.T\("Engine Arena — "\)[^;]+;',desktop)
    assert len(titles)==2 and all('releaseVersion' in title for title in titles)


def test_installer_guide_and_notice_are_shipped():
    setup=(ROOT/'installer/EngineArena.iss').read_text(encoding='utf-8')
    notice=re.search(r'^InfoBeforeFile=(.+)$',setup,re.M)[1]
    assert (ROOT/'installer'/notice).is_file()
    assert __version__ in (ROOT/'installer'/notice).read_text(encoding='utf-8')
    docs=(ROOT/'installer/public-docs.txt').read_text().splitlines()
    for name in ('USER_GUIDE.html','USER_GUIDE.md','V1_REVIEW.md'):
        assert name in docs and (ROOT/'docs'/name).is_file()
    assert r'\User guide"; Filename: "{app}\docs\USER_GUIDE.html"' in setup


def test_setup_keeps_existing_workspaces_behind_explicit_choice():
    setup=(ROOT/'installer/EngineArena.iss').read_text(encoding='utf-8')
    commands=setup.split('[Run]',1)[1].split('[Code]',1)[0].splitlines()
    starts=[x for x in commands if 'EngineArena.exe' in x]
    assert len(starts)==2 and all("skipifsilent" in x for x in starts)
    assert 'Parameters: "--workspaces"' in starts[0] and starts[0].endswith('Check: HasSavedWorkspace')
    assert '--workspaces' not in starts[1] and starts[1].endswith('Check: not HasSavedWorkspace')
    for item in ('startup-workspace.json',r'Data\arena.sqlite3',r'Data\backups'):
        assert '{localappdata}\\EngineArena\\'+item in setup
    for item in ('arena-badge.png','arena-portrait.png'):
        assert (ROOT/'installer'/item).read_bytes().startswith(b'\x89PNG\r\n\x1a\n')
    assert (ROOT/'installer/arena-badge.png').read_bytes() in (ROOT/'ui/engine-arena.ico').read_bytes()


def test_offline_guide_is_current_and_all_package_inputs_resolve(tmp_path):
    from scripts import render_user_guide as guide
    from unittest.mock import patch
    import shutil
    docs=ROOT/'docs'
    work=tmp_path/'docs'
    work.mkdir()
    for inventory,folder in [('source-scripts.txt','scripts'),('public-docs.txt','docs')]:
        names=(ROOT/'installer'/inventory).read_text(encoding='utf-8').splitlines()
        assert len(names)==len(set(n.casefold() for n in names))
        for name in names:
            source=ROOT/folder/Path(name.replace('\\','/'))
            assert source.is_file() and source.resolve().is_relative_to(ROOT/folder)
            if folder=='docs':shutil.copyfile(source,work/source.name)
    expected=(docs/'USER_GUIDE.html').read_text(encoding='utf-8')
    with patch.object(guide,'DOC',work):
        guide.main()
    assert (work/'USER_GUIDE.html').read_text(encoding='utf-8')==expected
    assert '<h1>Engine Arena '+__version__+'</h1>' in expected
    assert 'http' not in ''.join(re.findall(r'<(?:img|script)[^>]+src="([^"]+)"',expected))


def test_language_check_also_works_before_the_first_build(tmp_path):
    import json
    import shutil
    import subprocess
    import sys
    shutil.copytree(ROOT/'locales',tmp_path/'locales')
    (tmp_path/'scripts').mkdir()
    script=tmp_path/'scripts/check_locales.py'
    shutil.copyfile(ROOT/'scripts/check_locales.py',script)
    assert not (tmp_path/'test-output').exists()
    subprocess.run([sys.executable,str(script)],cwd=tmp_path,check=True,capture_output=True,timeout=30)
    output=json.loads((tmp_path/'test-output/languages-catalogs.json').read_text(encoding='utf-8'))
    assert not output['errors'] and len(output['catalogs'])==8
