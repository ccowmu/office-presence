# office-presence

Shows who is in the cclub office. The `$office` chat command and the
monitoring stack on newyakko read it.

Names are opt-in. A member shows up by name only after they register a device
with `$office -r <mac>`. Everyone else is only counted, and the count is an
estimate.

## How it works

```
room LAN (192.168.1.0/24)                     newyakko
                                              /var/lib/office-presence/feed/
albatross  ARP scan, each 30 s  --ssh-->        albatross-neighbors.feed
condor     Kea leases,          --ssh-->        condor-leases.feed
           DHCP reservations,                   condor-gear.feed
           each minute                                 |
motion sensor bridge (planned)  --ssh-->        room-motion.feed
                                                       |
                                       office-presence container (:5001)
                                         |                  |
                                  $office (bot)     Prometheus (/metrics)
```

Each room host pushes its data to newyakko over ssh. newyakko cannot reach
the room LAN, so nothing is pulled. Each sender has its own key, and the key
can only run `presence-receive`. That script writes the push to
`<source>-<kind>.feed` through a temporary file, so the service never reads
half a file.

The service reads the feed folder every 5 seconds:

- A feed older than 15 minutes is not used.
- A device is present while a fresh `neighbors` feed (a LAN scan) lists it.
  It is gone after 10 minutes with no sighting, so a phone that sleeps for a
  few minutes does not leave and come back.
- If no scan is fresh, the service uses the `leases` feeds.
- If no presence feed is fresh, the service does not guess. `$office` says
  "No office data for 3h", with the age of the newest data.
- A feed file that cannot be read is skipped. The other feeds still work.

Kea leases last 10 minutes, so a lease can outlive the device by that much.
The ARP scan shows who answers now, so it wins when it is fresh. The leases
are the backup. The ARP table of condor is not used: its entries stay for 20
minutes after a device leaves.

## Several sources

Each sender works without the others. If condor stops, the albatross scan
still works, and the other way around. Prometheus alerts when a single feed
stops for an hour, and when no feed is fresh for 15 minutes. The runbook for
each alert is in `docs/wiki/Alerts-Runbook.md` of `ccowmu/server-rebuild`.

To add another scanner, for example a Pi on the room LAN, install
`senders/lan-scan` there with its own key and source name. The service
merges all fresh feeds.

## What the service knows about a device

| Class | Source | Shown as |
|---|---|---|
| Member | `data/registrations.config` (`$office -r`) | name and time in the office |
| Club gear | DHCP reservations on condor, `data/gear.config` | `$office gear` |
| Ignored | `ignorelist.config` | not shown, not counted |
| Fixture | present more than 90% of the last 7 days | not counted |
| Other | everything else | counted as an estimate |

`data/gear.config` lives in the data volume, not in git. One device per line:
`aa:bb:cc:dd:ee:ff bambu-printer`. A club machine cannot be registered to a
member.

## How the count works

The service only sees devices on the office network. Some people bring three
devices, and some bring none that join the network. So the count is an
estimate, and it learns from corrections.

### Signals

| Signal | Meaning | Start weight |
|---|---|---|
| members | registered members who are present | 1, fixed |
| phones | unregistered phones (type from the DHCP hostname) | 1.0 |
| lone | other personal devices that came without a phone or member | 0.8 |
| companions | devices that came within 3 minutes of a phone or member, or that often arrive with one | 0.1 |
| occupied | 1 when a person or recent motion is seen; learns people with no device on the network | 0.0 |

Club gear, ignored devices and devices that are present more than 90% of the
last 7 days are not counted.

Two devices also join a group when they arrive within 3 minutes of each other
on at least 3 visits, and on at least half of the visits of the device that
comes less often. A drop-out shorter than 30 minutes does not start a new
visit. Arrivals of more than 4 devices in 3 minutes (a meeting) do not count,
and a group never holds more than 4 devices. Phones in one group count once.

### Corrections

`$office count 4` tells the service that 4 people are in the office now. The
service stores the count with the signals of that moment, and fits the
weights again:

- The fit starts from the start weights. Each correction moves the weights a
  part of the way, so one wrong count does no harm.
- A correction counts half as much after 30 days, so the model follows
  changes in habits.
- With 5 or more corrections, a correction far from the others is dropped.
- The spread of the corrections gives the range, for example "About 4 people (3-5)".
- One correction per person each 10 minutes. No correction is stored while
  the data is stale.
- `$office` shows the corrected count for 1 hour. The room page can send a
  correction too, and can end one.

The weights and the corrections count are in `/json` and `/metrics`.

## Privacy

- Registered names are the only names that the service shows.
- The history (`data/presence.db`) stores a keyed hash of each MAC, not the
  MAC. The key is random and stays in the same database.
- The history keeps 30 days (`PRESENCE_RETENTION_DAYS`).
- A correction stores the count, the signal counts and a keyed hash of the
  nick. The hash only limits how often one person can correct.
- `/metrics` exports counts and times only, no names and no MACs.

## Motion sensor

The sensor is not installed yet. Its bridge pushes a `motion` feed with one
line per sensor: `<sensor-id> <unix time of the last motion>`. The bridge must
push at least every 15 minutes, also when nothing moves, or the feed counts as
stale.

When the motion feed is fresh:

- If no device is present but there was motion in the last 15 minutes,
  `$office` says that the sensor saw movement.
- If people are present, `$office` adds the time of the last motion. A long
  time with no motion suggests that a laptop was left behind.

## API

| Method | Path | Params | Returns |
|---|---|---|---|
| GET | `/plain` | | chat text, for example `In the office: alice (2h 15m). About 4 people (3-5).` |
| GET | `/gear` | | `Online: doorbot, printer. Offline: ledbox.` |
| GET | `/json` | | members, estimate, gear, last motion and the age of each feed |
| POST | `/reg` | `nick`, `mac` | `success`, or `failure` with status 400 |
| POST | `/dereg` | `nick`, `mac` | `success` or `failure` |
| POST | `/list` | `nick` | JSON list of MACs, or `failure` with status 400 |
| POST | `/count` | `nick`, `count` | a short text; 400 for a bad count, 409 when blind, 429 when too soon |
| GET | `/health` | | 200 when the data is fresh, 503 when not |
| GET | `/metrics` | | Prometheus text format |

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `PRESENCE_FEED_DIR` | `/feed` | Feed folder (read only) |
| `PRESENCE_DATA_DIR` | `data` | Registrations, gear list, history |
| `PRESENCE_IGNORE_FILE` | `ignorelist.config` | MACs to ignore |
| `PRESENCE_DEPART_AFTER` | `600` | Seconds with no sighting before a device is gone |
| `PRESENCE_STALE_AFTER` | `900` | Age in seconds after which a feed is not used |
| `PRESENCE_RETENTION_DAYS` | `30` | Days of history to keep |
| `PRESENCE_PORT` | `5001` | HTTP port |
| `PRESENCE_OUT_DIR` | none | Folder for `count.json`, the head count for the room |

## Setup

### newyakko

`host/presence/setup.sh` in `ccowmu/server-rebuild` sets up the receiving
side. It makes the `presence` account, the feed folder and the sshd block,
and installs `presence-receive` from this checkout. Run it once per sender
key:

```sh
sudo host/presence/setup.sh --key albatross.pub --source albatross --from 141.218.0.0/16
sudo host/presence/setup.sh --key condor.pub --source condor --from 141.218.0.0/16
```

Each key can only run `presence-receive <source>`. Then start the container
with the ccawmunity stack: `docker compose up -d --build office-presence`.

### albatross (or another Linux host on the room LAN)

```sh
apt install arp-scan
install -d -m 700 /etc/office-presence
ssh-keygen -t ed25519 -N "" -C albatross-presence -f /etc/office-presence/id_ed25519
cp senders/sender.conf.example /etc/office-presence/sender.conf   # then edit it
install -m 755 senders/lan-scan /usr/local/bin/office-presence-scan
cp senders/office-presence-ssh.service senders/office-presence-scan.service \
   senders/office-presence-scan.timer /etc/systemd/system/
systemctl enable --now office-presence-ssh.service office-presence-scan.timer
```

Without `arp-scan`, the script pings the /24 and reads the kernel ARP table.

`office-presence-ssh.service` keeps one ssh connection open, and each scan
sends its push over it. sshd on newyakko then sees a few logins a day, not
one every 30 seconds. If the connection is down, the scan connects directly.
condor does the same with `ControlPersist`.

### condor (pfSense)

Copy `senders/condor-push` and `senders/condor-setup` to condor, then run
`sh condor-setup presence@<newyakko address>` as root. The script makes a key,
installs the push script and adds a cron line to `config.xml`. It prints the
line for `authorized_keys`.

A pfSense reinstall keeps only `config.xml`. After a reinstall, the cron line
is still there, but the script and the key are gone. Run `condor-setup` again.

## Room instance

room-core runs a second office-presence container with the same image. It
works when newyakko is down. room-core scans the room LAN itself and writes
the scan to its own feed folder. It does not push to newyakko.

### Scan

1. Install the scan on room-core:

   ```sh
   apt install arp-scan
   install -d -m 700 /etc/office-presence
   install -d /var/lib/office-presence/feed /var/lib/office-presence/data
   cp senders/sender.conf.example /etc/office-presence/sender.conf
   install -m 755 senders/lan-scan /usr/local/bin/office-presence-scan
   ```

2. In `/etc/office-presence/sender.conf`, set `PRESENCE_IFACE`,
   `PRESENCE_LOCAL_DIR=/var/lib/office-presence/feed` and
   `PRESENCE_SOURCE=roomcore`. The source name can only have lower-case
   letters and digits. The default is the host name without other characters.
3. Install the trigger folder, the units and the fast timer:

   ```sh
   cp senders/office-presence.tmpfiles /etc/tmpfiles.d/office-presence.conf
   systemd-tmpfiles --create /etc/tmpfiles.d/office-presence.conf
   cp senders/office-presence-scan.service senders/office-presence-scan.path \
      senders/office-presence-scan-fast.timer /etc/systemd/system/
   systemctl daemon-reload
   systemctl enable --now office-presence-scan.path office-presence-scan-fast.timer
   ```

The scan writes `roomcore-neighbors.feed` through a temporary file, in the
same format as `presence-receive`. The fast timer scans each 15 seconds. Do
not enable `office-presence-scan.timer` on the same host.

`office-presence-scan.path` starts a scan when `/run/office-presence/scan-now`
changes. The cclub-os api container touches this file after a door event. Give
it the folder through a bind mount, not the file:
`/run/office-presence:/run/office-presence`. The tmpfiles line makes the file
for user 10001, the user of the api container. Do not touch the file more
than once each 5 seconds, because systemd stops a unit that starts too often.

### One head count

The room page and `$office` show the same head count. `office-count` on
room-core sends a correction from the room page to newyakko, and reads the
estimate and the corrections of the chat back each 20 seconds. A correction
holds for 1 hour. The newest one counts.

1. On newyakko, make the folder for the answer. The container of
   office-presence writes `count.json` there (`PRESENCE_OUT_DIR=/out`):

   ```sh
   install -d -m 755 /var/lib/office-presence/out
   ```

2. On room-core, make a key, and install it on newyakko with
   `host/presence/setup.sh --key roomcore.pub --source roomcore --from <address>`:

   ```sh
   ssh-keygen -t ed25519 -N "" -C roomcore-presence -f /etc/office-presence/id_ed25519
   ```

3. On room-core, set `PRESENCE_HOST`, `PRESENCE_KEY`, `PRESENCE_COUNT_IN` and
   `PRESENCE_COUNT_OUT` in `/etc/office-presence/sender.conf`. Then install
   the service:

   ```sh
   install -m 755 senders/office-count /usr/local/bin/office-count
   cp senders/office-count.service /etc/systemd/system/
   systemctl daemon-reload
   systemctl enable --now office-count.service
   ```

`count.json` holds the estimate, its range, the last correction and the nick
of its sender. It holds no names of the people in the office.

### Registrations

Registrations stay on newyakko, because `$office -r` writes them there.
room-core copies them each 10 minutes over ssh. The key of room-core can only
run `registrations-export`. If newyakko is down, the last copy stays in use.

1. On room-core, make the key:

   ```sh
   ssh-keygen -t ed25519 -N "" -C room-core-registrations \
      -f /etc/office-presence/registrations_ed25519
   ```

2. On newyakko, install the export script and add the public key to the
   `authorized_keys` of the account in `PRESENCE_REG_HOST`. Put the data
   folder of the office-presence container in the `command=` part:

   ```sh
   install -m 755 senders/registrations-export /usr/local/bin/registrations-export
   ```

   ```
   command="/usr/local/bin/registrations-export /path/to/office-presence/data",restrict ssh-ed25519 AAAA... room-core-registrations
   ```

   The account must be able to read `registrations.config` in that folder.
3. On room-core, set `PRESENCE_REG_HOST`, `PRESENCE_REG_KEY` and
   `PRESENCE_DATA_DIR=/var/lib/office-presence/data` in
   `/etc/office-presence/sender.conf`. Then install the pull:

   ```sh
   install -m 755 senders/registrations-pull /usr/local/bin/office-presence-registrations-pull
   cp senders/office-presence-registrations.service \
      senders/office-presence-registrations.timer /etc/systemd/system/
   systemctl daemon-reload
   systemctl enable --now office-presence-registrations.timer
   ```

The export prints one `<mac> <nick>` line per registration and an end line
with the count. The pull checks each line and the count. Then it replaces
`registrations.config` in one step, with mode 600. If ssh fails or the output
is bad, the old copy stays.

The room copy is read only. Do not send `/reg` or `/dereg` to the room
instance, because the next pull replaces the file.

### Container

Start the room container with `/var/lib/office-presence/feed` as `/feed` (read
only) and `/var/lib/office-presence/data` as the data folder
(`PRESENCE_DATA_DIR`).

## Development

```sh
uv sync
uv run pytest
uv run ruff check . && uv run ruff format --check .
shellcheck senders/presence-receive senders/lan-scan senders/condor-push senders/condor-setup
uv run ruff check senders/registrations-export senders/registrations-pull senders/office-count
```

The tests use made-up MACs only. Do not commit real MACs or lease files.
