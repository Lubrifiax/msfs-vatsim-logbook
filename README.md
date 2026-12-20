# ✈ Carnet de vol — a self-hosted logbook for MSFS and VATSIM

*[Version française](README.fr.md)*

A flight logbook that runs on your own server (Raspberry Pi, NAS, old PC…) and that you open from your PC, tablet or phone. It gathers your SimBrief plans, your VATSIM history and your Microsoft Flight Simulator flights in one place, helps you plan the next ones, and keeps you company in flight, radio included.

No account, no cloud, no subscription: everything stays on your machine. The interface is in English and French.

![In flight, with the ATC transcription](docs/screenshots/3-in-flight-atc.png)

## Features

**Logbook**
- Imports your SimBrief plans and VATSIM history automatically. Offline flights are recorded by a small program on the gaming PC.
- World map with your real flight tracks, filterable logbook, statistics, records and badges.
- Delete one or several logbook entries; deleted VATSIM sessions and SimBrief plans are not imported again.
- A score for every landing: touchdown rate, centreline, distance past the threshold, bounces, with a tip for next time.

**Flight planning**
- Suggests destinations where the runway suits your aircraft, for the flight time you want.
- Live weather, recommended runway for the wind, terrain check and safe altitude.
- Top of climb / top of descent on the map, with the rate to fly.
- Real SIDs, STARs and approaches from MSFS (through the bridge and Little Navmap), airway routing.
- Airspace classes (A to G, restricted areas) crossed by the route, with the radio to plan for each, drawn on every map (needs Little Navmap).
- Light and dark themes, clean sidebar layout, readable in full screen on a second monitor or a tablet.
- ICAO flight plan ready to file on VATSIM, or opened pre-filled in VATSIM's form.
- Taxi charts for any airport, taken from your MSFS scenery through Little Navmap (or real-world OpenStreetMap data), with your aircraft live on the tarmac and the taxi route to the runway or your stand.
- "Where to fly now?": airports with controllers online.

**In flight (on a tablet next to you)**
- Automatic flight phase detection, matching checklists and reminders (altimeter in hPa and inHg, lights, 250 kt below FL100, gear, descent, fuel).
- Terrain map with nearby runways, and a warning if the arrival runway is short, unpaved or unlit.
- Frequency to call, transponder code for the country, and the exact phrase to say. UNICOM when nobody controls the area.
- The airspace class you are in and the next one ahead, with what it requires (clearance, radio contact).

**Radio help**
- Live transcription of what controllers say, on your PC with Whisper, listening to vPilot only. Each message is explained with the readback to give.
- Nothing is ever transmitted on VATSIM: you do the talking.
- Radio training with a synthetic controller voice and automatic correction.
- A full radio sheet for each flight.

| Planning | Map | Statistics |
|---|---|---|
| ![Planning](docs/screenshots/2-flight-planning.png) | ![Map](docs/screenshots/1-world-map.png) | ![Statistics](docs/screenshots/4-statistics.png) |

## Installation

You need a machine with **Docker** and **Docker Compose**, switched on while you fly.

```bash
git clone https://github.com/Lubrifiax/msfs-vatsim-logbook.git
cd msfs-vatsim-logbook
docker compose up -d --build
```

No git? Download the ZIP (green **Code › Download ZIP** button) and unzip it on the server.

Open `http://YOUR-SERVER-IP:8080` and pick English with the flag at the top right. The first start takes a minute or two while it downloads the airport, runway and navaid database (OurAirports). If port 8080 is taken, change the left port in `docker-compose.yml` (e.g. `"8090:8080"`). Set your time zone there too (`TZ=`).

### Your accounts

In **Settings**, enter your Navigraph alias or SimBrief Pilot ID and your VATSIM CID, click **Save**, then **Sync**.

### The gaming PC (Windows, MSFS 2020/2024)

Click **PC program** at the top right of the logbook. The ZIP downloads in the interface language; unzip it on the gaming PC.

- `start_bridge.bat`: links the simulator to the logbook. Start it before or during your flight.
- `listen_atc.bat`: controller transcription. Start it with vPilot open.
- `start_bridge_demo.bat`, `listen_atc_demo.bat`: try everything without the simulator.

On first launch it checks for Python (and installs it with winget if missing), then installs the Python libraries for your Windows account. **No administrator rights** are requested, unless Flight Simulator itself runs as administrator (a SimConnect rule). All files are plain text, open them with Notepad to see what they do.

Optional: with [Little Navmap](https://albar965.github.io/littlenavmap.html) and its MSFS database, the bridge also sends SIDs, STARs, approaches, airways and airspace boundaries without the simulator running.

If something doesn't work, **Settings › Check my setup** tests every link and tells you what to fix.

## Updating

In the project folder:

```bash
git pull
docker compose up -d --build
```

Your data in `./data` is kept. After an update that changes the bridge, download the PC program again from the logbook.

Each version is listed in the [changelog](CHANGELOG.md). Your installed version is shown in **Settings › Check my setup**, which also tells you when a newer one is out. Please mention it when you [report a problem](https://github.com/Lubrifiax/msfs-vatsim-logbook/issues).

## Good to know

- There is **no authentication**: it's made for your local network. Don't expose it to the Internet as is.
- Your data (SQLite database, airport data, daily backups) lives in `./data`. Back up that folder.
- The ATC transcription isn't perfect. When in doubt, "say again".
- The bridge is Windows/MSFS only (it uses SimConnect).

## License

Free software under the **GNU GPL v3** (see [LICENSE](LICENSE)): you can use, modify and share it, as long as modified versions stay free under the same license.

Included libraries and data: Leaflet (BSD-2), Chart.js (MIT), topojson-client and world-atlas (ISC), Natural Earth (public domain). Data fetched at runtime: OurAirports (public domain), aviationweather.gov, Open-Meteo / Copernicus DEM, VATSIM, SimBrief.

Bug reports and ideas are welcome in the [issues](https://github.com/Lubrifiax/msfs-vatsim-logbook/issues).
