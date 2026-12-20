# Changelog

Each version below matches the `VERSION` file of the repository. The version you are running is shown in
**Settings › Check my setup › Version**: mention it when you report a problem.

*Chaque version ci-dessous correspond au fichier `VERSION` du dépôt. La version installée est affichée dans
**Réglages › Vérifier ma configuration › Version** : indique-la quand tu signales un problème.*

## 1.7

- Logbook: entries can now be deleted. Tick one or several flights (or the header box to select them
  all) and press "Delete", or use "Delete this flight" in a flight's detail panel. Everything that
  makes up the flight goes with it: VATSIM session, track, simulator session, landings, linked
  SimBrief plan and notes. Deleted VATSIM sessions and SimBrief plans are remembered so the next
  sync does not bring them back. A flight in progress cannot be deleted.
- Deleting a SimBrief plan from its panel also stops it from being imported again.

## 1.6.2

- PC bridge: fixed installer.ps1 failing to start ("Unexpected token -bit"). Typographic quotes in the
  English messages were read by PowerShell as string delimiters; they are now plain apostrophes.

## 1.6.1

- In flight: as soon as the wheels touch the ground, the taxi chart takes the place of the map in the
  "Situation" card (aircraft on the tarmac, taxi route, runway or stand to reach); the map comes back
  after takeoff. "Enlarge" still opens it full size.

## 1.6

- New look: a dark sidebar for navigation and connection status, clean panels on a neutral background,
  one accent colour (magenta, the route colour of real avionics) and IBM Plex Sans / Plex Mono with
  fixed-width figures, shipped with the app (no download at run time). Selections use dark ink;
  amber is now kept for warnings only.
- Light and dark themes: button "Theme" in the sidebar (auto follows the system, then light, then dark).
  Maps, charts and the world map follow the theme.
- In flight: a flight-phase bar (parking to arrival) and the instrument strip drawn as a dark dashboard
  band in both themes.
- On narrow screens the top bar keeps the same dark style; the theme button stays available.

## 1.5.3

- In flight: the checklist moves up, right under "Radio and settings"; the "Situation" map now takes half
  the width and stays in view while you scroll the right-hand column. Reminders, ATC instructions and
  the arrival briefing are laid out in a grid underneath.

## 1.5.2

- In flight: the nine instrument tiles (altitude to transponder) always stay on one line on a computer,
  from 1,100 px wide, with text that scales with the screen instead of wrapping onto a second line.
- Top bar on laptop screens: shorter status pills so the language button never goes off screen.

## 1.5.1

- Full screen and large monitors: every page now uses the whole width (logbook, statistics, in flight,
  learn, settings) instead of a centred 1,280 px column; maps, charts and the taxi chart grow with the
  screen height, and wide screens get roomier layouts (larger planning panel, bigger flight map, two even
  columns in flight from 2,200 px). Small screens and phones are unchanged.

## 1.5

- Taxi charts from the simulator itself: with Little Navmap installed, the bridge sends the airport layout
  exactly as it is in your MSFS scenery (taxiways and their names, holding points, parking spots and gates,
  aprons, runways), including add-on airports and small airfields missing from OpenStreetMap. It works
  without Internet and becomes the default chart; OpenStreetMap stays available with one click.
- The chart is requested from the bridge the first time you open it (or when you get close to the airport
  in flight) and appears within half a minute; it is then kept until the Little Navmap database changes.
- Aircraft position on the chart is now checked with a light request instead of reloading the whole chart,
  and charts are kept in memory on the server: smoother on big airports.

## 1.4.2

- Taxi chart: links to the official charts of the airport on ChartFox (worldwide, VATSIM account) and, for
  US airports, the FAA airport diagram on AirNav, to check the OpenStreetMap chart against them.

## 1.4.1

- In flight, when no plan was prepared for the departure airport, the taxi chart picks the runway facing the
  wind as the default destination.

## 1.4

- Taxi charts for every airport, drawn from real-world OpenStreetMap data: runways at their real width with
  numbers and threshold markings, taxiways with their names, aprons, terminals, stands and holding points.
  A satellite view is one click away.
- Your aircraft is shown live on the tarmac, rotated to its heading, with where you are ("on taxiway A",
  "at stand 12", "on runway 27L").
- Taxi route: pick a runway (holding point) or a stand, or click one on the chart, and the app draws the
  path and writes the instruction: "Taxi via P, A, A4 to holding point A4 of runway 25L", with the
  runways you cross, distance and taxi time. In flight the route follows the aircraft.
- Where: "🛞 Taxi chart" buttons in planning (departure and arrival), in the radio sheet and on the map;
  in the In flight tab the chart appears by itself on the ground and below 2,000 ft near an airport.
- The chart is downloaded once per airport from the Overpass API and kept 30 days. Some small airfields
  are not mapped in detail in OpenStreetMap.

## 1.3.4

- VFR altitude over high terrain: the safety margin is now 1,000 ft above the highest point near the route
  (the 2,000 ft mountain margin is for IFR only), and the semicircular rule only applies above 3,000 ft
  above the ground, as in the regulations. Example: MT77 → S64 (highest point 6,300 ft) goes from 9,500 ft
  with 8 NM of cruise to 7,500 ft with 19 NM.
- When terrain still forces a short cruise, the warning gives the highest point and its distance, and
  reminds you that in VFR you can go around peaks through the valleys.
- Flight time: computed from the climb, cruise and descent profile plus the circuit or approach, instead of
  a flat 15 minutes added to the cruise time.

## 1.3.3

- VATSIM flight plan from or to an airfield without a 4-letter ICAO code (S64, MT77, 8S0…): the plan now
  uses ZZZZ with the real code in DEP/, DEST/ or ALTN/, as ICAO and VATSIM require. Before, "S640031" was
  read by VATSIM as airport S640 with an enroute time of 031.

## 1.3.2

- VATSIM flight plan: the ICAO text now ends with the fuel endurance (item 19, `-E/HHMM`), so the
  "Fuel Endurance" field is filled when the text is pasted into "Import ICAO FPL".

## 1.3.1

- Cruise altitude on short flights: light aircraft and turboprops now aim for a cruise over about 60 % of
  the route (jets still climb higher), and the altitude is rounded to the nearest valid level below the
  target instead of above. Example: a 53 NM VFR hop in a C172 goes from 6,500 ft (20 NM of cruise) to
  4,500 ft (31 NM). When terrain forces a high altitude, a note says so.

## 1.3

- Airspace classes A to G: with Little Navmap, the bridge now sends airspace boundaries (classes A–G, control
  zones, restricted, prohibited and danger areas). They are drawn on the maps ("Airspace" box), listed along
  the planned route with the expected altitude and the radio to plan (also in the radio sheet), and shown
  in flight: the class you are in, the next one ahead, and a reminder before entering one that requires
  a clearance. A VFR route through class A gets a warning.
- VATSIM flight plan: new button that opens VATSIM's form already filled in, times included. The VATSIM
  page can drop the leading zero when a time is pasted into its fields (0055 becomes 55): the plan now
  shows each time in plain words (1 h 12) and reminds you to keep 4 digits. A duration typed as 45 is
  read as 45 minutes.
- Descent reminder: it was missing when the destination came from an old entry or when the flight was low
  (VFR). The destination now comes from the most reliable source (entered for this flight, VATSIM flight
  plan, current or recent planning, SimBrief), the top of descent is computed down to the circuit (VFR)
  or 3,000 ft above the field (IFR), and the reminder also shows during a climb that runs late. Without a
  destination, a reminder asks for one.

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
