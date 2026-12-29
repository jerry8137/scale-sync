# Scale sync

A small local service that reads a Xiaomi Bluetooth scale and uploads each finished weigh-in to Google Health. It does not use the Xiaomi Home app, Zepp Life, or Mi Fit while it is running.

The scale has to be within Bluetooth range of the computer running this service. A Raspberry Pi, a Linux PC, or a Mac left near the bathroom all work. This cloud machine cannot hear your scale.

## What it supports

| Scale | How it is read | Extra setup |
| --- | --- | --- |
| Mi Smart Scale, Mi Smart Scale 2 | Plain Bluetooth advertisement | None |
| Mi Body Composition Scale, Mi Body Composition Scale 2 | Plain advertisement with impedance | Height, age, and sex if you want body fat |
| Xiaomi Smart Scale S200 | Encrypted advertisement | Scale MAC and bind key |
| Xiaomi Body Composition Scale S400 / S400 Pro | Encrypted advertisement | Scale MAC and bind key |

Weight and, when the scale measured it, an estimated body-fat percentage are written to Google Health. Heart rate from an S400 is stored on the status page. The Google Health API does not accept heart-rate writes.

Body fat is calculated from weight and impedance. It is a fitness estimate and will not match the Xiaomi app exactly.

## Run it

Python 3.11 or newer, and a Bluetooth adapter.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
cp config.example.toml config.toml
python -m scale_sync scan
```

Step on the scale while `scan` is running. Note the address. Put it in `config.toml` under `scale.mac` if more than one scale might be nearby.

```bash
python -m scale_sync run
```

Open [http://127.0.0.1:8787](http://127.0.0.1:8787). The first classic-scale reading is ignored until the service has seen someone step on, so a leftover broadcast from the previous weigh-in is not uploaded again.

To look at the status page without a scale:

```bash
python -m scale_sync run --demo
```

## Google Health

Google Fit's API is the old path. This service writes to the Google Health API, which is what the Google Health app reads.

1. Open the Google Health app and sign in with the personal Google account that should receive the weigh-ins. Workspace accounts cannot link to Google Health.
2. In Google Cloud, create a project, enable the **Google Health API**, and configure the OAuth consent screen as **External**.
3. Add that same Google account as a test user.
4. On Data Access, add these scopes:
   - `https://www.googleapis.com/auth/googlehealth.health_metrics_and_measurements.writeonly`
   - `https://www.googleapis.com/auth/googlehealth.health_metrics_and_measurements.readonly`
5. Create an OAuth client of type **Desktop**. Download the JSON and save it as `client_secret.json` next to `config.toml`.
6. Start the service and click **Connect Google Health**.

While the Cloud project is in Testing, Google expires the refresh token after 7 days. Connect again when uploads start failing, or publish the project if you want the token to last.

Read access is used only to avoid uploading the same weigh-in twice after a retry.

## S200 and S400 bind key

Those models encrypt the measurement. The bind key is created when the scale is first added to a Xiaomi account. After you have copied the key, the app does not need to stay installed.

1. Add the scale to Xiaomi Home once, and finish one measurement.
2. Use a Xiaomi cloud token extractor, signed in to that same account, and copy the scale's MAC address and BLE key.
3. Put both in `config.toml`. The key is 32 hex characters.

On a Mac, Bluetooth often hides the hardware address. Set `scale.mac` so the encrypted packet can be decrypted. Linux and a Raspberry Pi usually expose the address directly.

Close Xiaomi Home while you test. The scale sends the useful advertisement when the phone app is not holding the connection.

## Config

`config.example.toml` shows every setting.

- `person.height_cm`, `person.age`, and `person.sex` enable the body-fat estimate.
- `person.min_weight_kg` and `person.max_weight_kg` keep a guest weigh-in from being uploaded. The reading is still saved locally.
- `scale.profile_id` keeps one S400 user slot. `0` accepts every slot.

Readings live in `data/readings.sqlite`. The Google token lives in `data/token.json`. Neither file is meant to be committed.

## Tests

```bash
pip install -e ".[dev]"
pytest
```
