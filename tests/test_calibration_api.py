"""M6 calibration ingestion/persistence gates with explicitly synthetic data."""
import copy
import csv
import io
import math

import pytest
from test_analysis_groups import client


def fixture_data(client):
    p = client.get("/api/examples/office").json()
    p["scene"].update(widthM=5000.0, heightM=5000.0, buildings=[], candidates=[])
    p["scene"]["stations"] = p["scene"]["stations"][:1]
    station = p["scene"]["stations"][0]
    station.update(x=2500.0, y=2500.0, z=30.0, feederLossDb=2.0, txPowerDbm=30.0)
    station["antenna"].update(kind="omni", gainDbi=4.0)
    radio = p["radioConfig"]
    radio.update(gridStepM=500.0, pathLossExponent=2.4, receiverGainDbi=1.5, model="log-distance", referenceDistanceM=1.0)
    rows = []
    # Independent scalar expression; never uses the fitted module as a source.
    for horizontal in [100, 130, 160, 200, 260, 340, 450, 600, 800, 1050, 1400, 1800]:
        distance = math.sqrt(horizontal ** 2 + 28 ** 2)
        pl0 = 32.44 + 20 * math.log10(radio["frequencyHz"] / 1e6) + 20 * math.log10(1 / 1000)
        rx = 30 + 4 + 1.5 - 2 - pl0 - 10 * 3.25 * math.log10(distance)
        rows.append({"stationId": station["id"], "xM": 2500 + horizontal, "yM": 2500.0, "zM": 2.0,
                     "frequencyHz": radio["frequencyHz"], "rxDbm": rx, "measurementKind": "single-station-rx"})
    return p, rows


def test_template_csv_import_preview_read_export_and_hash_verify(client):
    p, rows = fixture_data(client)
    template = client.get("/api/calibrations/template")
    assert template.status_code == 200
    assert template.content.startswith(b"\xef\xbb\xbf")
    columns = next(csv.reader(io.StringIO(template.content.decode("utf-8-sig"))))
    assert columns == ["stationId", "xM", "yM", "zM", "frequencyHz", "rxDbm", "measurementKind"]
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=columns)
    writer.writeheader()
    writer.writerows(rows)
    response = client.post("/api/calibrations/import", json={"project": p, "csv": "\ufeff" + stream.getvalue()})
    assert response.status_code == 200, response.text
    imported = response.json()
    assert imported["rowCount"] == 12 and imported["measurements"] == rows
    response = client.post("/api/calibrations/preview", json={"project": p, "measurements": imported["measurements"],
                          "seed": 13, "validationFraction": 0.25, "synthetic": True})
    assert response.status_code == 200, response.text
    record = response.json()
    assert record["synthetic"] is True and record["fieldValidation"] == "unverified"
    assert record["fit"]["fittedExponent"] == pytest.approx(3.25, abs=1e-12)
    assert record["metrics"]["validation"]["after"]["rmseDb"] < 1e-10
    assert record["sampleCounts"]["trainingGroups"] == 8 and record["sampleCounts"]["validationGroups"] == 4
    id = record["calibrationId"]
    assert client.get(f"/api/calibrations/{id}").json() == record
    assert client.get(f"/api/calibrations/{id}/export").json() == record
    summary = client.get("/api/calibrations").json()[0]
    assert summary["rowCount"] == 12 and "rawMeasurements" not in summary and "projectSnapshot" not in summary
    renamed = copy.deepcopy(p)
    renamed["name"] = "metadata change only"
    assert client.post(f"/api/calibrations/{id}/verify", json={"project": renamed}).json()["matches"] is True
    changed = copy.deepcopy(p)
    changed["radioConfig"]["pathLossExponent"] += 0.1
    assert client.post(f"/api/calibrations/{id}/verify", json={"project": changed}).json()["matches"] is False
    assert client.get(f"/api/calibrations/{id}").json() == record
    assert p["radioConfig"]["pathLossExponent"] == 2.4


@pytest.mark.parametrize("change", ["missing-source", "wrong-kind", "boolean-seed", "unknown-station", "small-sample", "fraction", "height", "huge-finite-rx"])
def test_invalid_preview_never_creates_success_record(client, change):
    p, rows = fixture_data(client)
    payload = {"project": p, "measurements": rows, "seed": 0, "validationFraction": 0.25, "synthetic": True}
    if change == "missing-source":
        del payload["synthetic"]
    elif change == "wrong-kind":
        rows[0]["measurementKind"] = "total-rssi"
    elif change == "boolean-seed":
        payload["seed"] = True
    elif change == "unknown-station":
        rows[0]["stationId"] = "not-known"
    elif change == "small-sample":
        payload["measurements"] = rows[:5]
    elif change == "fraction":
        payload["validationFraction"] = 0.5
    elif change == "height":
        rows[0]["zM"] = 501
    elif change == "huge-finite-rx":
        for row in rows:
            row["rxDbm"] = 1e308
    response = client.post("/api/calibrations/preview", json=payload)
    assert response.status_code == 422, response.text
    assert client.get("/api/calibrations").json() == []


def test_csv_unknown_station_and_bad_units_rejected(client):
    p, _ = fixture_data(client)
    text = "stationId,xM,yM,zM,frequencyHz,rxDbm,measurementKind\nunknown,10,10,2,2.4,-80,single-station-rx\n"
    assert client.post("/api/calibrations/import", json={"project": p, "csv": text}).status_code == 422
    assert client.get("/api/calibrations").json() == []
