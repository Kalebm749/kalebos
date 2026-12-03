"""KalebOS themes. Default is 'aero': Frutiger Aero in copper, forest green and muddy red."""


def _t(**kw):
    return kw


THEMES = {
    # glossy copper chrome, forest-green glass, a dusk of deep muddy red at the bottom of the sky
    'aero': _t(
        sky=('#58a46d', '#1f5230', '#4a1e19'),          # top, middle, bottom of the backdrop
        glass='#0e2418', glass_edge='#1c4a2e',
        rim=('#f0b982', '#b87333', '#6f3f17'),           # copper: light, mid, dark
        fg='#f5ecd9', dim='#a9b39a', ink='#2a1c10',
        accent='#f0b982', accent2='#d98b4a',
        good='#8fd49b', warn='#e8a24f', bad='#e2806e',
        red='#6b2b24', red_l='#9a4a3d',
        field='#f3e9d3', field_dim='#8a7a5e',
        orb=('#7fd08f', '#2e7d46', '#12331d'),
    ),
    # the red end of the palette: muddy red sky, green glass
    'copper': _t(
        sky=('#a05a45', '#5e241d', '#1c0e0b'),
        glass='#1a1410', glass_edge='#4a2a20',
        rim=('#f4c18a', '#c27a38', '#6f3f17'),
        fg='#f7ecd8', dim='#b8a48a', ink='#2a1c10',
        accent='#f4c18a', accent2='#e09a52',
        good='#9bd6a4', warn='#ecab58', bad='#ee8c78',
        red='#7a2f26', red_l='#a85546',
        field='#f4e8d0', field_dim='#8a7656',
        orb=('#e8a56a', '#a85a22', '#4a2008'),
    ),
    # the green end: forest canopy sky
    'forest': _t(
        sky=('#6fb682', '#215c37', '#0b1f13'),
        glass='#0b1f14', glass_edge='#1d4a2d',
        rim=('#e9b27a', '#a9692e', '#5e3412'),
        fg='#eef3e3', dim='#9db59f', ink='#1c2a1c',
        accent='#e9b27a', accent2='#cc8140',
        good='#9fe0aa', warn='#e1a04f', bad='#d9776a',
        red='#6b2b24', red_l='#94463a',
        field='#eef2de', field_dim='#6f8268',
        orb=('#8fe0a0', '#2f8a4c', '#0f3a1e'),
    ),
    # classic sky-blue Aero, for nostalgia
    'sky': _t(
        sky=('#7cc4ee', '#2b7fc0', '#0b2f5b'),
        glass='#0c2238', glass_edge='#1d4a70',
        rim=('#e8f4ff', '#79b8e8', '#2d6a9f'),
        fg='#f2f8ff', dim='#9fb8cf', ink='#0c2238',
        accent='#bfe3ff', accent2='#7cc4ee',
        good='#8fe0a6', warn='#f0c060', bad='#f0907c',
        red='#6b2b24', red_l='#9a4a3d',
        field='#f2f8ff', field_dim='#6f8aa3',
        orb=('#9be0ff', '#2f8ad0', '#0d3866'),
    ),
}
DEFAULT_THEME = 'aero'
