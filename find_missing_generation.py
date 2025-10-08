import json
import sys
from pathlib import Path
import csv


def load_output(path='output.json'):
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"{path} not found")
    with p.open('r', encoding='utf-8') as f:
        return json.load(f)


def extract_capacity_ids(capacity_data):
    """Return a mapping of plant identifier -> plant name from capacity_data.

    Returns a dict where keys are stringified plant ids and values are plant
    names (or empty string if unavailable). The function attempts common key
    names for both id and name fields.
    """
    out = {}
    if not capacity_data:
        return out

    data = capacity_data.get('response', {}).get('data') if isinstance(capacity_data, dict) else capacity_data
    if data is None:
        data = []

    for item in data:
        plant_id = None
        plant_name = None

        # find id
        for key in ('plantid', 'plantId', 'plantID', 'plant_code', 'plantCode'):
            if key in item and item[key] is not None:
                plant_id = str(item[key])
                break

        # find name
        for key in ('plantName', 'plant_name', 'plant'):
            if key in item and item[key] is not None:
                plant_name = str(item[key])
                break

        # fallback: any key containing 'plant' for id or name
        if plant_id is None:
            for k, v in item.items():
                if 'plant' in k.lower() and v is not None:
                    plant_id = str(v)
                    break

        if plant_name is None:
            # try keys that look like a name
            for k, v in item.items():
                if any(s in k.lower() for s in ('name', 'plantname')) and v is not None:
                    plant_name = str(v)
                    break

        if plant_id is not None:
            out[plant_id] = plant_name or ''

    return out


def extract_generation_ids(generation_data):
    ids = set()
    if not generation_data:
        return ids

    data = generation_data.get('response', {}).get('data') if isinstance(generation_data, dict) else generation_data
    if data is None:
        data = []

    for item in data:
        for key in ('plantCode', 'plantcode', 'plantId', 'plantid'):
            if key in item and item[key] is not None:
                ids.add(str(item[key]))
                break
        else:
            for k, v in item.items():
                if 'plant' in k.lower() and v is not None:
                    ids.add(str(v))
                    break
    return ids


def main(output_path='output.json', out_txt='missing-generation-data.txt'):
    try:
        obj = load_output(output_path)
    except FileNotFoundError as e:
        print(e, file=sys.stderr)
        return 2

    cap = obj.get('capacity_data') if isinstance(obj, dict) else obj
    gen = obj.get('generation_data') if isinstance(obj, dict) else None

    cap_map = extract_capacity_ids(cap)
    gen_ids = extract_generation_ids(gen) if gen is not None else set()

    # collect hydro plant names to exclude (from CSV) — case-insensitive compare
    hydro_csv = Path('hydro-generation-data-2024.csv')
    hydro_names = set()
    if hydro_csv.exists():
        try:
            with hydro_csv.open('r', encoding='utf-8') as fh:
                reader = csv.DictReader(fh)
                # 'Plant Name' expected column per provided CSV
                for row in reader:
                    name = row.get('Plant Name') or row.get('PlantName')
                    if name:
                        hydro_names.add(name.strip().lower())
        except Exception:
            # if CSV parsing fails, ignore and proceed without exclusions
            hydro_names = set()

    # build list of missing ids, excluding those whose plantName matches hydro CSV
    missing = []
    for pid, pname in cap_map.items():
        if pid in gen_ids:
            continue
        if pname and pname.strip().lower() in hydro_names:
            # exclude because present in hydro CSV
            continue
        missing.append(pid)
    missing = sorted(missing)

    p = Path(out_txt)
    # write CSV header and rows: plantid,plantName
    with p.open('w', encoding='utf-8') as f:
        f.write('plantid,plantName\n')
        for m in missing:
            name = cap_map.get(m, '')
            # escape comma in name if present by wrapping in quotes
            if ',' in name or '"' in name:
                safe = '"' + name.replace('"', '""') + '"'
            else:
                safe = name
            f.write(f"{m},{safe}\n")

    print(f"Wrote {len(missing)} missing plant ids to {out_txt}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
