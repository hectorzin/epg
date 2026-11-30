# Deliberate Spanish display-name associations

The EPG owner controls these equivalences in the generator's alias configuration.
They are display-name aliases on the listed XMLTV channel IDs; they do not authorize
Xtream ID clones. Keep them when updating `aliases.json` or the Spanish publication
policy unless the owner explicitly changes the decision.

## Restored from the functional reference

These names were configured by the owner in commit
`8eebd3c65881e2d6592815f23dac871ef1439b00` and are restored from that reference:

| XMLTV ID | Display names |
| --- | --- |
| `mv1` | M+ Estrenos 2; M+ Cine; M+ Cine Selección |
| `dcesp` | M+ Cine Español 2; M+ Cine Español 3 |
| `cpacci` | M+ Acción 3 |
| `cpcome` | M+ Comedia 2 |
| `cpcole` | M+ Drama 3 |
| `mclas` | M+ Clásicos 2; M+ Clásicos 3 |
| `mindi` | M+ Indie 2 |
| `mellav` | M+ VAMOS 3 HD; M+VAMOS 3 4K; M+ VAMOS 3 FULL HD |
| `tvg2` | TVG 2 Internacional |
| `cima.es.a3cine` | Atrescine Internacional |

The strings above intentionally match the reference spelling, punctuation and
capitalization. Their restoration is a deliberate owner configuration, not a claim
that a shared TVG-ID or a generator-cloned schedule independently proves identity.

## Manually confirmed by the owner

| XMLTV ID | Display name | Provenance |
| --- | --- | --- |
| `cpcole` | M+ Drama 3 | Manually checked in the user's conversations; also present in the functional reference. |
| `csurOrange` | Canal Sur Internacional | Manually checked in the user's conversations. |

## Keep separate

Do not attach Canal Sur 2 to `csurOrange`, M+ Drama 2 to `cpcole`, M+ Acción 2 to
`cpacci`, TVG to `tvg2`, or Dark and M+ Terror to one another. Keep thematic channels
without accredited programming separate. Existing denials of ambiguous Xtream clone
IDs remain in force; these display-name aliases do not remove those denials.
