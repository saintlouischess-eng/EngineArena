"""Workspace-local desktop startup options. The browser owns panel geometry."""
from pathlib import Path


def should_maximize(ui):
    if not isinstance(ui, dict) or ui.get('startupMaximized') is not True:
        return False
    name, layouts = ui.get('startupLayout'), ui.get('layouts')
    if not isinstance(name, str) or not name or not isinstance(layouts, dict):
        return False
    item = layouts.get(name)
    return isinstance(item, dict) and isinstance(item.get('panels'), dict)


def import_legacy_layout(folder, ui):
    """Convert the opt-in 2.0.0 preset once. An explicit empty selection wins."""
    if 'startupLayout' in ui or not isinstance(ui.get('layouts', {}), dict):
        return False
    marker = Path(folder) / 'startup-layout.txt'
    try:
        if not marker.is_file() or marker.stat().st_size > 128:
            return False
        if marker.read_text(encoding='utf-8-sig').strip().casefold() != 'superwide standings':
            return False
    except (OSError, UnicodeError):
        return False
    layouts = ui.setdefault('layouts', {})
    name = 'Superwide Standings'
    index = 2
    while name in layouts:
        name = f'Superwide Standings ({index})'
        index += 1
    panels = ui.get('panels')
    panels = dict(panels) if isinstance(panels, dict) else {}
    for key in ('standings', 'focus', 'search', 'moves', 'live'):
        panel = panels.get(key)
        panels[key] = dict(panel if isinstance(panel, dict) else {},
                           visible=True, floating=False, maximized=False)
    panels['focus'].update(controlsHidden=False, clocks=dict(
        placement='above', arrangement='row', order='white', height=60, digits=22,
        width=180, boardMax=0, names=True, details=False))
    panels['live']['cardColumns'] = 2
    sizes = ui.get('textSizes')
    layouts[name] = dict(
        panels=panels, workspaceMode='desk', deskTab='standings', compactNav=False,
        searchStats=dict(columns=4, scale=100), searchHistoryFocus=False, searchSide='auto',
        fitLiveBoards=False, boardCount=128, focus3d=False, moveDetails=True, moveFont=18,
        fontSize=20, textSizes=dict(sizes if isinstance(sizes, dict) else {}, standings=19),
        dashboardAllColumns=False)
    ui.update(startupLayout=name, startupMaximized=True)
    return True
