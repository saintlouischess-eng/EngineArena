from copy import deepcopy
from arena.startup_layout import import_legacy_layout, should_maximize


def test_opt_in_and_clear(tmp_path):
    ui = {'layouts': {'Wide': {'panels': {}}}}
    assert not import_legacy_layout(tmp_path, ui)
    assert not should_maximize(ui)
    ui.update(startupLayout='Wide', startupMaximized=True)
    assert should_maximize(ui)
    for value in ('no', False, 1, None):
        assert not should_maximize(dict(ui, startupMaximized=value))
    for value in ('', 'Gone', None, [], True):
        assert not should_maximize(dict(ui, startupLayout=value))
    assert not should_maximize(dict(ui, layouts={'Wide': None}))


def test_superwide_migration_once(tmp_path):
    f=tmp_path/'startup-layout.txt'
    f.write_text('Superwide Standings\n',encoding='utf-8-sig')
    ui={'panels':{'live':{'cardColumns':6}},'layouts':{'Superwide Standings':{'panels':{}}}}
    old=deepcopy(ui)
    assert import_legacy_layout(tmp_path,ui)
    assert should_maximize(ui)
    choice=ui['startupLayout']
    assert choice=='Superwide Standings (2)' and len(ui['layouts'])==2
    assert ui['panels']==old['panels']
    selected=ui['layouts'][choice]
    assert selected['panels']['live']['cardColumns']==2 and selected['searchStats']['columns']==4
    assert selected['deskTab']=='standings'
    ui['startupLayout']=''
    assert not import_legacy_layout(tmp_path,ui)
    assert not should_maximize(ui)
    assert len(ui['layouts'])==2


def test_unknown_marker_does_nothing(tmp_path):
    for data in (b'Other',b'\xff',b'x'*150):
        (tmp_path/'startup-layout.txt').write_bytes(data)
        prefs={}
        assert not import_legacy_layout(tmp_path,prefs) and prefs=={}
