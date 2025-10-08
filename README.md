# EIA-data
tool to get plant level EIA data

## Using this script

- Request your own EIA API Key: https://www.eia.gov/opendata/register.php
- Create a `.env` file in the root of the directory.
- Put your API key in the `.env` as:

	API_KEY={YOUR_API_KEY_HERE}

- Create a python virtual environment (example commands for zsh on macOS):

	python3 -m venv .venv

- Activate the venv:

	source .venv/bin/activate

- Install required dependencies from `requirements.txt`:

	pip install -r requirements.txt

- Optional: Run script to get data from EIA:

	python fetch_data.py

- Process data:

	python process_data.py

Notes:
- You can also set the `API_KEY` as an environment variable instead of using a `.env` file.
- Do not commit your `.env` file — a `.gitignore` has been added to ignore it.

If you want to test the code after installation, remember to activate the `.venv` first since dependencies are installed in the virtual environment.
