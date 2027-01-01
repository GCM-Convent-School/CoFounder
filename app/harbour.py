"""The picture on the dashboard: your projects as boats, and CoFounder as the lighthouse.

Everything in it means something. Full sail: the project has been reviewed. A flag: decisions waiting, and how many.
The lamp turns while an agent works. The sky is the time of day. No colour is set here; style.css holds them all.
"""
import html

e = lambda x: html.escape(str(x), quote=True)
# Where boats lie, best places first: the front row from the lighthouse outwards, then the row behind it.
BERTHS = ((1095, 398, 1.1), (900, 404, 1.1), (700, 396, 1.1), (500, 403, 1.1), (800, 306, .8), (600, 311, .8), (400, 305, .8), (300, 397, 1.1), (997, 334, .8), (225, 312, .8))


def sky(hour):
    return "dawn" if 5 <= hour < 8 else "day" if 8 <= hour < 17 else "dusk" if 17 <= hour < 20 else "night"


def boat(up=True, flag=0):
    """One boat, its waterline at 0,0. The light comes from the left."""
    sails = ('<path class="sail" d="M4-84Q44-48 38-15L4-13Z"/><path class="lit" d="M4-84Q20-46 17-14L4-13Z"/><path class="jib" d="M-3-76Q-9-40-31-14L-3-14Z"/>' if up else
             '<path class="sail" d="M4-20H37Q41-16 37-12H4Z"/><path class="jib" d="M-3-76Q-9-40-31-14L-3-14Z"/>')
    mark = '<circle class="flag" cy="-98" r="14"/><text class="count" y="-92.5">%d</text>' % flag if flag else '<path class="sail" d="M1-88l15 5-15 5Z"/>' if up else ""
    return ('<path class="wood" d="M-1.5-88H1.5V-8H-1.5Z"/>%s<path class="hull" d="M-37-10H39Q33 7 22 11H-23Q-33 6-37-10Z"/><path class="shade" d="M-35-3H37Q32 8 22 11H-23Q-32 7-35-3Z"/>'
            '<path class="rim" d="M-37-10H39L38-6H-36Z"/>%s') % (sails, mark)


def icon(n, up=True):
    return '<svg class="boat c%d" viewBox="-42 -94 86 108" aria-hidden="true">%s</svg>' % (n % 10, boat(up))


BACK = ('<defs><linearGradient id="sky" x2="0" y2="1"><stop class="s1"/><stop class="s2" offset="1"/></linearGradient><linearGradient id="sea" x2="0" y2="1"><stop class="w1"/><stop class="w2" offset="1"/></linearGradient>'
        '<linearGradient id="ray" x1="1"  x2="0"><stop class="r1"/><stop class="r2" offset="1"/></linearGradient><linearGradient id="tower" x2="1"><stop class="t1"/><stop class="t2" offset="1"/></linearGradient></defs>'
        '<path fill="url(#sky)" d="M0 0H1200V250H0Z"/>'
        '<g class="stars"><circle cx="520" cy="38" r="1.6"/><circle cx="610" cy="92" r="1.2"/><circle cx="700" cy="30" r="1.8"/><circle cx="770" cy="118" r="1.2"/><circle cx="858" cy="52" r="1.5"/><circle cx="930" cy="104" r="1.3"/><circle cx="1140" cy="40" r="1.7"/><circle cx="1172" cy="122" r="1.2"/><circle cx="330" cy="22" r="1.3"/><circle cx="452" cy="128" r="1.3"/></g>'
        '<circle class="glow" cx="800" cy="128" r="74"/><circle class="sun" cx="800" cy="128" r="38"/>'
        '<g class="cloud"><path d="M560 196c4-22 32-28 46-14 10-30 58-32 68-2 20-14 46 0 46 16Z"/><path d="M905 92c4-16 24-20 34-10 8-22 42-24 50-2 15-9 33 1 33 12Z"/><path d="M150 214c5-20 30-24 42-12 12-26 50-26 58 2 16-10 36 0 36 10Z"/></g>'
        '<path class="far" d="M0 232Q90 176 170 204T330 190Q400 150 480 200T690 214Q780 180 860 212T1200 190V256H0Z"/><path class="mid" d="M0 244Q120 208 230 232T470 226Q560 206 640 236T900 236L1200 228V262H0Z"/>'
        '<path fill="url(#sea)" d="M0 248H1200V460H0Z"/><path class="glint" d="M740 256h120M762 268h78M746 282h104M778 298h50M768 316h66"/>'
        '<path class="wave" d="M40 282q22-8 44 0t44 0M300 268q18-6 36 0t36 0M480 346q24-9 48 0t48 0M70 352q24-9 48 0t48 0M690 356q24-9 48 0t48 0M960 350q24-9 48 0t48 0M260 442q28-10 56 0t56 0M700 446q28-10 56 0t56 0"/>')
LAND = ('<path class="rock" d="M876 326Q898 284 944 272L982 236Q1020 212 1068 216L1126 196Q1168 184 1200 186V338Q1120 322 1040 332T876 326Z"/><path class="rockdark" d="M1068 216L1126 196Q1168 184 1200 186V338Q1140 326 1086 329Q1102 280 1068 216Z"/>'
        '<path class="grass" d="M944 272L982 236Q1020 212 1068 216L1126 196Q1168 184 1200 186V206Q1160 204 1120 218T1040 238Q990 246 944 272Z"/><path class="foam" d="M866 328Q900 320 940 329T1040 334T1130 328T1204 338"/>'
        '<path class="wall" d="M1104 176h58v34h-58Z"/><path class="roof" d="M1096 178l37-27 37 27Z"/><path class="window" d="M1116 186h11v12h-11ZM1139 186h11v12h-11Z"/>'
        '<path fill="url(#tower)" d="M1016 222L1026 84H1058L1068 222Q1042 232 1016 222Z"/><path class="band" d="M1023.500 118h37l2.300 30h-41.600ZM1019 180h46l2.200 30q-25 8-50.400 0Z"/>'
        '<path class="roof" d="M1018 78h48v8h-48Z"/><path class="lamp" d="M1030 52h24v26h-24Z"/><path class="roof" d="M1024 53q18-27 36 0Z"/><path class="wood" d="M1041 30h2v12h-2ZM1030 52h1.500v26h-1.500ZM1052.500 52h1.500v26h-1.500Z"/>')
BEAM = '<path fill="url(#ray)" d="M1042 60L260-30V120L1042 70Z"/><circle class="halo" cx="1042" cy="65" r="26"/>'


def scene(boats, hour, working=False):
    """boats: (link, name, colour, reviewed, waiting), the most important first."""
    out = []
    for n, ((x, y, size), (href, name, colour, up, flag)) in enumerate(zip(BERTHS, boats)):
        say = "%s, %s" % (name, "%d to decide" % flag if flag else "nothing to decide" if up else "not reviewed yet")
        out.append((y, '<a href="%s" class="c%d" aria-label="%s"><title>%s</title><g transform="translate(%d %d) scale(%s)"><path class="mirror" d="M-26 15H28L20 21H-16ZM-16 25H24L14 30H-8Z"/><g class="bob b%d">%s</g><text class="name%s" y="%s">%s</text></g></a>' % (
            e(href), colour % 10, e(say), e(say), x, y, size, n % 3, boat(up, flag), "" if size > 1 else " small", 40 if size > 1 else 36, e(name))))
    return '<svg class="scene %s" viewBox="0 0 1200 460" preserveAspectRatio="xMaxYMax slice" role="group" aria-label="Your projects">%s<g id="beam">%s</g>%s%s</svg>' % (
        sky(hour), BACK, BEAM if working else "", LAND, "".join(x[1] for x in sorted(out, key=lambda x: x[0])))


def strip(colour, hour, up=True):
    """The same water, close up, with one project's boat on it."""
    return ('<svg class="scene near %s" viewBox="700 120 460 150" preserveAspectRatio="xMaxYMax slice" aria-hidden="true">%s<g class="c%d" transform="translate(1076 246)"><path class="mirror" d="M-26 15H28L20 21H-16Z"/><g class="bob">%s</g></g></svg>'
            % (sky(hour), BACK, colour % 10, boat(up)))


MARK = '<svg class="mark" viewBox="0 0 24 24" aria-hidden="true"><path class="ray" d="M10 6.500L1 3V10ZM14 6.500L23 3V10Z"/><path class="stem" d="M9 4.500Q12 1 15 4.500V8.500H9ZM9.300 10H14.700L16.500 22H7.500Z"/></svg>'
ICONS = {"desk": "M4 20V8l8-5 8 5v12M9 20v-6h6v6", "talk": "M4 5h16v11H11l-5 4v-4H4Z", "scan": "M10.500 4a6.500 6.500 0 1 0 0 13 6.500 6.500 0 0 0 0-13M15.500 15.500L21 21", "critic": "M12 3l8 3v6c0 5-4 8-8 9-4-1-8-4-8-9V6ZM9 9l6 6M15 9l-6 6",
         "explain": "M5 6h14M5 11h14M5 16h8", "brain": "M5 20V11M12 20V4M19 20v-7", "retro": "M5 12a7 7 0 1 0 2.500-5.300M5 4v4h4", "shared": "M5 4h5v16H5ZM14 4h5v16h-5ZM10 8h4",
         "build": "M8 7l-5 5 5 5M16 7l5 5-5 5M13.500 5l-3 14", "review": "M4 12.500l5 5L20 6.500"}


def glyph(agent):
    return '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="%s"/></svg>' % ICONS[agent]
