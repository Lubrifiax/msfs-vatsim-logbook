# Changelog

Each version below matches the `VERSION` file of the repository. The version you are running is shown in
**Settings › Check my setup › Version**: mention it when you report a problem.

*Chaque version ci-dessous correspond au fichier `VERSION` du dépôt. La version installée est affichée dans
**Réglages › Vérifier ma configuration › Version** : indique-la quand tu signales un problème.*

## 1.2

- "In flight": VFR or IFR switch in the radio card. By default it follows the flight prepared in Plan,
  otherwise the aircraft type (light aircraft → VFR). It used to assume IFR when the Plan page had been
  reloaded, which gave IFR phrases on a VFR flight.
- VFR at a small airfield without a tower in real life: the app no longer tells you to call the centre
  that happens to cover the area. It gives UNICOM 122.800 and mentions the centre as optional once airborne.
- VFR in flight with only a centre online: the call is marked as optional (classes E/G), with a reminder
  that it is required before entering controlled airspace.
- Better station names for area control centres (Paris, Marseille, Bordeaux, Brest, Reims, London…).

## 1.1

- "In flight": a new flight no longer starts in the arrival phases (taxi in, shutdown) when the page
  stayed open since the previous flight. The previous landing is forgotten when the simulator starts a new
  session, when the aircraft is moved to another airport, when the engines are restarted after shutdown,
  and as soon as the aircraft is airborne.

## 1.0

First public release.

- **Logbook**: automatic import of SimBrief plans and VATSIM history, offline flights recorded by the
  Flight Simulator bridge, world map with real tracks, statistics, records, badges, landing score.
- **Flight planning**: destination suggestions suited to the aircraft, live weather, recommended runway,
  terrain check, top of climb / top of descent with a real cruise segment even on short flights,
  SIDs/STARs/approaches from MSFS, airway routing, ICAO flight plan for VATSIM, "Where to fly now?".
- **In flight**: phase detection, checklists, reminders, terrain map with runway warnings, frequency,
  transponder code and phrase to say, UNICOM when nobody controls the area.
- **Radio**: live ATC transcription with Whisper (vPilot sound only), explanations and readbacks,
  radio training, radio sheet.
- **Gaming PC program**: one-click download from the logbook, English or French, no administrator rights.
- English and French interface, automatic daily backups, version check against GitHub.
