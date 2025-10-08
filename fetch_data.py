import requests
import json
import os
from time import sleep

# Load API key from environment or .env file if present
BASE_URL = "https://api.eia.gov/v2"


def load_api_key():
    # Always load API key from the local .env file in the repository root.
    env_path = os.path.join(os.path.dirname(__file__), '.env')
    try:
        with open(env_path, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith('#'):
                    continue
                if '=' not in line:
                    continue
                k, v = line.split('=', 1)
                if k.strip() == 'API_KEY':
                    return v.strip().strip('"').strip("'")
    except FileNotFoundError:
        raise RuntimeError(f".env file not found at {env_path}. Create a .env with API_KEY=your_key")

    # If the file exists but no API_KEY entry was found, raise
    raise RuntimeError("API_KEY not found in .env. Please add a line like: API_KEY=your_key")


API_KEY = load_api_key()
if not API_KEY:
    raise RuntimeError("API_KEY not found. Please create a .env file with API_KEY=your_key or set the API_KEY environment variable.")


def get_json_with_retries(url, params, retries=3, backoff=1):
    last_exc = None
    for attempt in range(retries):
        try:
            r = requests.get(url, params=params, timeout=30)
            if r.status_code == 200:
                return r.json()
            # retry on 5xx
            if 500 <= r.status_code < 600:
                last_exc = requests.HTTPError(f"{r.status_code} Server Error: {r.text[:200]}")
                sleep(backoff)
                backoff *= 2
                continue
            r.raise_for_status()
        except Exception as exc:
            last_exc = exc
            if attempt == retries - 1:
                break
            sleep(backoff)
            backoff *= 2
    if last_exc:
        raise last_exc
    raise RuntimeError("get_json_with_retries failed without exception")


def fetch_capacity(state="MT", year="2024"):
    url = f"{BASE_URL}/electricity/operating-generator-capacity/data/"
    params = {
        'api_key': API_KEY,
        'frequency': 'monthly',
        'data[0]': 'nameplate-capacity-mw',
        'data[1]': 'operating-year-month',
        'data[2]': 'latitude',
        'data[3]': 'longitude',
        'data[4]': 'county',
        'facets[stateid][]': state,
        'facets[status][]': 'OP',
        'start': f"{year}-01",
        'end': f"{year}-12",
        'length': 5000
    }
    return get_json_with_retries(url, params)


def fetch_generation(state="MT", year="2024"):
    url = f"{BASE_URL}/electricity/facility-fuel/data/"
    params = {
        'api_key': API_KEY,
        'frequency': 'annual',
        'data[0]': 'generation',
        'facets[state][]': state,
        'start': year,
        'end': year,
        'length': 5000
    }
    return get_json_with_retries(url, params)


if __name__ == '__main__':
    # simple CLI to fetch and save raw responses
    import argparse
    parser = argparse.ArgumentParser(description='Fetch EIA capacity and generation data and save to output.json')
    parser.add_argument('--state', default='MT')
    parser.add_argument('--year', default='2024')
    parser.add_argument('--out', default='output.json')
    args = parser.parse_args()

    cap = fetch_capacity(state=args.state, year=args.year)
    gen = fetch_generation(state=args.state, year=args.year)
    with open(args.out, 'w', encoding='utf-8') as f:
        json.dump({'capacity_data': cap, 'generation_data': gen}, f, ensure_ascii=False, indent=2)
    print(f'Wrote {args.out}')
