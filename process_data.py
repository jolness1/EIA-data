import pandas as pd
import json
import sys
from fetch_data import fetch_capacity, fetch_generation


def normalize_capacity_json(cap_json):
    # cap_json is metadata + possibly data
    resp = cap_json.get('response', {})
    data = resp.get('data', [])
    if not data:
        return pd.DataFrame()
    df = pd.json_normalize(data)
    # normalize column names
    df.columns = [c.replace('-', '_') for c in df.columns]
    
    if 'plantid' not in df.columns:
        return df
    
    df['plantid'] = df['plantid'].astype(str)
    
    # coerce numeric nameplate before aggregating
    if 'nameplate_capacity_mw' in df.columns:
        df['nameplate_capacity_mw'] = pd.to_numeric(df['nameplate_capacity_mw'], errors='coerce')
    
    
    if 'operating_year_month' in df.columns:
        # sort by date to get most recent
        df = df.sort_values(by=['plantid', 'generatorid', 'operating_year_month'] if 'generatorid' in df.columns else ['plantid', 'operating_year_month'])
        
        # For each plant+generator combination, keep only the most recent month
        if 'generatorid' in df.columns:
            df_recent = df.groupby(['plantid', 'generatorid'], as_index=False).last()
        else:
            df_recent = df.groupby('plantid', as_index=False).last()
    else:
        df_recent = df.copy()
    
    # sum nameplate capacity across all generators for each plant
    if 'nameplate_capacity_mw' in df_recent.columns:
        capacity_sum = df_recent.groupby('plantid', as_index=False)['nameplate_capacity_mw'].sum()
    else:
        capacity_sum = df_recent.groupby('plantid', as_index=False).size().rename(columns={'size': 'count'})
    
    # Get metadata from one row per plant since data is monthly
    metadata_cols = ['plantid', 'period', 'stateid', 'stateName', 'sector', 'sectorName', 
                    'entityid', 'entityName', 'plantName', 'latitude', 'longitude', 
                    'county', 'status', 'statusDescription', 'operating_year_month',
                    'balancing_authority_code', 'balancing_authority_name',
                    # include energy source identifiers/descriptions from capacity rows
                    'energy_source_code', 'energy_source_desc']
    existing_metadata_cols = [c for c in metadata_cols if c in df_recent.columns]
    
    # Take the first row per plant for metadata (they should all have same plant-level info)
    metadata_df = df_recent.groupby('plantid', as_index=False)[existing_metadata_cols].first()
    
    # Merge summed capacity with metadata
    result = metadata_df.merge(capacity_sum[['plantid', 'nameplate_capacity_mw']], on='plantid', how='left')
    
    return result


def normalize_generation_json(gen_json):
    resp = gen_json.get('response', {})
    data = resp.get('data', [])
    if not data:
        return pd.DataFrame()
    df = pd.json_normalize(data)
    df.columns = [c.replace('-', '_') for c in df.columns]
    return df


def aggregate_generation(gen_df):
    if gen_df.empty:
        return gen_df

    # generation values are strings per docs; coerce to numeric
    gen_df['generation'] = pd.to_numeric(gen_df['generation'], errors='coerce').fillna(0)

    # If explicit total rows exist (fuel2002 == 'ALL' or primeMover == 'ALL'), prefer them.
    def get_total_candidates(df):
        if 'fuel2002' in df.columns:
            f = df[df['fuel2002'] == 'ALL']
            if not f.empty:
                return f
        if 'primeMover' in df.columns:
            f = df[df['primeMover'] == 'ALL']
            if not f.empty:
                return f
        return None

    total_candidates = get_total_candidates(gen_df)

    if 'plantCode' in gen_df.columns:
        if total_candidates is not None:
            agg = total_candidates.groupby(['plantCode', 'plantName', 'state'], as_index=False)['generation'].sum()
        else:
            # No explicit total rows: sum all generator/fuel rows per plant to get plant total
            agg = gen_df.groupby(['plantCode', 'plantName', 'state'], as_index=False)['generation'].sum()
    else:
        if total_candidates is not None:
            agg = total_candidates.groupby(['plantName', 'state'], as_index=False)['generation'].sum()
        else:
            agg = gen_df.groupby(['plantName', 'state'], as_index=False)['generation'].sum()
        agg = agg.rename(columns={'plantName': 'plantName'})
    # generation returned in MWh (per docs). Convert to average MW over the year.
    # avg MW = MWh / hours_per_year (8760)
    agg['generation_mw_avg'] = agg['generation'] / 8760.0
    agg['generation_unit'] = 'MWh'  # original unit
    agg['generation_mw_unit'] = 'MW'  # converted unit
    # capacity factor = avg MW / nameplate (computed later after merging if nameplate available)
    return agg


def load_manual_generation_csv(filepath='manual-generation-data-2024.csv'):
    """Load manual generation data from CSV file.

    This CSV contains generator-level rows (multiple rows per plant), so we aggregate
    generation up to the plant level (summing MWh) and compute average MW over the year.
    The function returns plant-level rows with columns matching the rest of the pipeline.
    """
    try:
        df = pd.read_csv(filepath)
        df.columns = [c.strip() for c in df.columns]

        if 'Plant Id' in df.columns and 'Net Generation(Megawatt hours)' in df.columns:
            # Create plantCode and plantName/state
            df['plantCode'] = df['Plant Id'].astype(str)
            df['plantName'] = df['Plant Name'] if 'Plant Name' in df.columns else None
            df['state'] = df['Plant State'] if 'Plant State' in df.columns else 'MT'

            # parse numeric generation (MWh) removing commas
            df['generation_raw'] = df['Net Generation(Megawatt hours)'].apply(
                lambda x: pd.to_numeric(str(x).replace(',', ''), errors='coerce') if pd.notna(x) else 0
            )

            # If generator-level ids exist, aggregate by plantCode; otherwise sum plant rows
            group_cols = ['plantCode', 'plantName', 'state']
            agg = df.groupby(group_cols, as_index=False)['generation_raw'].sum().rename(columns={'generation_raw': 'generation'})

            agg['generation_mw_avg'] = agg['generation'] / 8760.0
            agg['generation_unit'] = 'MWh'
            agg['generation_mw_unit'] = 'MW'

            return agg[['plantCode', 'plantName', 'state', 'generation', 'generation_mw_avg', 'generation_unit', 'generation_mw_unit']]
        else:
            print(f" Warning: Could not find required columns in {filepath}", file=sys.stderr)
            return pd.DataFrame()
    except FileNotFoundError:
        print(f" Warning: {filepath} not found, skipping manual generation data", file=sys.stderr)
        return pd.DataFrame()
    except Exception as e:
        print(f" Error loading {filepath}: {e}", file=sys.stderr)
        return pd.DataFrame()


def merge_capacity_generation(cap_df, gen_agg, hydro_df=None):
    """Merge capacity data with generation data from API and/or hydro CSV."""
    if cap_df.empty:
        if not gen_agg.empty:
            return gen_agg
        return pd.DataFrame()
    
    # start with ALL capacity data (so we don't lose hydro plants)
    # then add generation data where available
    merged = cap_df.copy()
    
    # initialize generation columns as None
    for col in ['plantCode', 'plantName_gen', 'state', 'generation', 'generation_mw_avg', 'generation_unit', 'generation_mw_unit']:
        if col not in merged.columns:
            merged[col] = None
    
    # merge API generation data if available (preferred source)
    if not gen_agg.empty and 'plantid' in merged.columns and 'plantCode' in gen_agg.columns:
        # match API generation to capacity by plantCode/plantid
        for idx, row in merged.iterrows():
            plantid = str(row['plantid'])
            gen_match = gen_agg[gen_agg['plantCode'] == plantid]
            if not gen_match.empty:
                gen_row = gen_match.iloc[0]
                merged.at[idx, 'plantCode'] = gen_row['plantCode']
                merged.at[idx, 'plantName_gen'] = gen_row['plantName']
                merged.at[idx, 'state'] = gen_row['state']
                merged.at[idx, 'generation'] = gen_row['generation']
                merged.at[idx, 'generation_mw_avg'] = gen_row['generation_mw_avg']
                merged.at[idx, 'generation_unit'] = gen_row['generation_unit']
                merged.at[idx, 'generation_mw_unit'] = gen_row['generation_mw_unit']

    # merge in manual CSV generation data only to fill missing generation values
    if hydro_df is not None and not hydro_df.empty:
        print(f"Attempting to fill missing generation from manual CSV ({len(hydro_df)} plant records)...")
        matched_count = 0
        # Match on plantid (from capacity) <-> plantCode (from manual CSV)
        if 'plantid' in merged.columns:
            # for rows without generation data yet, try to fill from manual CSV
            for idx, row in merged.iterrows():
                # only fill if we don't already have generation data (None or NaN or 0)
                existing_gen = row.get('generation')
                if pd.isna(existing_gen) or existing_gen in (None, 0):
                    plantid = str(row['plantid'])
                    hydro_match = hydro_df[hydro_df['plantCode'] == plantid]
                    if not hydro_match.empty:
                        hydro_row = hydro_match.iloc[0]
                        merged.at[idx, 'plantCode'] = hydro_row['plantCode']
                        merged.at[idx, 'plantName_gen'] = hydro_row['plantName']
                        merged.at[idx, 'state'] = hydro_row['state']
                        merged.at[idx, 'generation'] = hydro_row['generation']
                        merged.at[idx, 'generation_mw_avg'] = hydro_row['generation_mw_avg']
                        merged.at[idx, 'generation_unit'] = hydro_row['generation_unit']
                        merged.at[idx, 'generation_mw_unit'] = hydro_row['generation_mw_unit']
                        matched_count += 1
        print(f"Matched {matched_count} plants from manual CSV to fill missing generation")
    
    return merged


def consolidate_plants(merged_df):
    if merged_df.empty:
        return merged_df

    df = merged_df.copy()

    def canonical_name(row):
        for col in ('plantName_gen', 'plantName', 'plantName_x', 'plantName_y'):
            if col in row and pd.notna(row[col]):
                return str(row[col]).strip()
        return None

    df['canonical_plantName'] = df.apply(canonical_name, axis=1)

    # If plantid is available, prefer grouping by plantid so multiple generators at the
    # same plant are consolidated. We'll create a group key that is plantid when present,
    # otherwise the canonical plant name.
    def group_key(row):
        if 'plantid' in row and pd.notna(row.get('plantid')):
            return f"PID:{str(row['plantid']).strip()}"
        return f"NAME:{row['canonical_plantName']}" if row['canonical_plantName'] is not None else None

    df['group_key'] = df.apply(group_key, axis=1)

    # merge things that look like phases or generators of the same plant into single entries
    consolidation_map = {
        'NaturEner Glacier Wind Energy 1 & 2': [
            'NaturEner Glacier Wind Energy 1',
            'NaturEner Glacier Wind Energy 2'
        ],
        'Clearwater Wind I, II & III': [
            'Clearwater Wind I',
            'Clearwater Wind II',
            'Clearwater Wind III'
        ],
        'OREG 1 & 2': [
            'OREG 1 Inc',
            'OREG 2 Inc',
        ]
    }

    name_to_group = {}
    for group_name, parts in consolidation_map.items():
        for p in parts:
            if p is None:
                continue
            key = str(p).strip().lower()
            name_to_group[key] = group_name

    # Map known canonical names to consolidation groups regardless of whether the row
    def map_to_group(name):
        if pd.isna(name):
            return None
        return name_to_group.get(str(name).strip().lower())

    df['consolidation_group'] = df['canonical_plantName'].apply(map_to_group)

    # default consolidation group: if no manual mapping, prefer plantid-based grouping
    def default_group(row):
        if pd.notna(row.get('consolidation_group')):
            return row['consolidation_group']
        gk = row.get('group_key')
        if pd.notna(gk):
            if str(gk).startswith('PID:'):
                return str(gk)  # use PID:... as grouping key
            if str(gk).startswith('NAME:'):
                return row['canonical_plantName']
        return row['canonical_plantName']

    df['consolidation_group'] = df.apply(default_group, axis=1)

    if 'nameplate_capacity_mw' in df.columns:
        df['nameplate_capacity_mw'] = pd.to_numeric(df['nameplate_capacity_mw'], errors='coerce').fillna(0)
    else:
        df['nameplate_capacity_mw'] = 0

    if 'generation' in df.columns:
        df['generation'] = pd.to_numeric(df['generation'], errors='coerce').fillna(0)
    else:
        df['generation'] = 0

    # check generation_mw_avg exists or compute from generation (MWh)
    if 'generation_mw_avg' not in df.columns:
        df['generation_mw_avg'] = df['generation'] / 8760.0

    # group by consolidation_group (which may be PID:... or a name) and aggregate
    agg = df.groupby('consolidation_group', as_index=False).agg({
        'nameplate_capacity_mw': 'sum',
        'generation': 'sum',
        # we'll recompute generation_mw_avg from total generation after aggregation
        'generation_mw_avg': 'sum',
        # keep first non-null coordinates and other metadata
        'latitude': 'first',
        'longitude': 'first',
        'plantCode': 'first',
        'plantid': 'first',
        'state': 'first',
        'plantName_gen': 'first'
    })

    # recalculate generation_mw_avg from total generation (MWh) - 8760 hours per year
    agg['generation_mw_avg'] = agg['generation'] / 8760.0
    agg['generation_unit'] = 'MWh'
    agg['generation_mw_unit'] = 'MW'

    agg['capacity_factor'] = 0.0
    mask = agg['nameplate_capacity_mw'] > 0
    agg.loc[mask, 'capacity_factor'] = agg.loc[mask, 'generation_mw_avg'] / agg.loc[mask, 'nameplate_capacity_mw']
    agg['capacity_factor_pct'] = agg['capacity_factor'] * 100.0

    agg = agg.rename(columns={'consolidation_group': 'plantName_gen'})

    # We'll pick a readable plant name after merging with group_meta below.

    original_cols = df.columns.tolist()
    exclude_cols = set(['nameplate_capacity_mw', 'generation', 'generation_mw_avg', 'generation_unit', 'generation_mw_unit', 'capacity_factor', 'capacity_factor_pct', 'canonical_plantName', 'consolidation_group'])
    preserve_cols = [c for c in original_cols if c not in exclude_cols]

    if 'consolidation_group' not in preserve_cols:
        preserve_cols.insert(0, 'consolidation_group')

    group_meta = df.groupby('consolidation_group', as_index=False)[preserve_cols].first()
    group_meta = group_meta.rename(columns={'consolidation_group': 'plantName_gen'})

    # dedupe to ensure unique column labels before merging
    def dedupe_columns(df):
        cols = list(df.columns)
        seen = {}
        new_cols = []
        for c in cols:
            if c in seen:
                seen[c] += 1
                new_cols.append(f"{c}_{seen[c]}")
            else:
                seen[c] = 0
                new_cols.append(c)
        df.columns = new_cols
        return df

    agg = dedupe_columns(agg)
    group_meta = dedupe_columns(group_meta)

    merged = agg.merge(group_meta, on='plantName_gen', how='left', suffixes=('', '_meta'))

    def pick_readable_name(row):
        current = row.get('plantName_gen')
        # look for common metadata name columns
        for col in ('plantName', 'plantName_meta', 'plantName_gen_meta', 'plantName_x', 'plantName_y'):
            if col in row and pd.notna(row[col]):
                return str(row[col]).strip()
        # some deduping may have produced numbered suffixes; search for any column that contains 'plantname' and is not null
        for k, v in row.items():
            if 'plantname' in str(k).lower() and pd.notna(v):
                return str(v).strip()
        if isinstance(current, str) and current.startswith('PID:'):
            pid = row.get('plantid')
            if pd.notna(pid):
                return str(row.get('plantName', pid)).strip()
            return current.replace('PID:', '')
        return current

    merged['plantName_gen'] = merged.apply(pick_readable_name, axis=1)

    metrics = ['nameplate_capacity_mw', 'generation', 'generation_mw_avg', 'generation_unit', 'generation_mw_unit', 'capacity_factor', 'capacity_factor_pct']
    out_cols = ['plantName_gen'] + [c for c in preserve_cols if c != 'consolidation_group' and c != 'plantName_gen']
    for m in metrics:
        if m not in out_cols:
            out_cols.append(m)

    final_cols = [c for c in out_cols if c in merged.columns]
    for m in metrics:
        if m not in final_cols and m in merged.columns:
            final_cols.append(m)

    return merged[final_cols]


def main():
    try:
        cap_json = fetch_capacity()
    except Exception as e:
        print(f"Failed to fetch capacity: {e}", file=sys.stderr)
        cap_json = {'response': {}}

    try:
        gen_json = fetch_generation()
    except Exception as e:
        print(f"Failed to fetch generation: {e}", file=sys.stderr)
        gen_json = {'response': {}}

    # save raw responses for reference
    with open('output.json', 'w', encoding='utf-8') as f:
        json.dump({'capacity_data': cap_json, 'generation_data': gen_json}, f, ensure_ascii=False, indent=2)

    cap_df = normalize_capacity_json(cap_json)
    gen_df = normalize_generation_json(gen_json)

    gen_agg = aggregate_generation(gen_df)
    
    # load manual generation data from CSV (used only to fill missing generation entries)
    hydro_df = load_manual_generation_csv('manual-generation-data-2024.csv')

    merged = merge_capacity_generation(cap_df, gen_agg, hydro_df)
    # consolidate known multi-unit plants into single entries before computing metrics
    merged = consolidate_plants(merged)

    # only keep rows where we have valid generation values
    print(f"\n Before filtering: {len(merged)} total entries")
    merged = merged[merged['generation'].notna() & (merged['generation'] > 0)].copy()
    print(f" After filtering: {len(merged)} entries with generation data")

    # calculate capacity factor (generation_mw_avg / nameplate_capacity_mw)
    merged['generation_mw_avg'] = pd.to_numeric(merged['generation_mw_avg'], errors='coerce')
    merged['nameplate_capacity_mw'] = pd.to_numeric(merged['nameplate_capacity_mw'], errors='coerce')
    merged['capacity_factor'] = merged['generation_mw_avg'] / merged['nameplate_capacity_mw']
    merged['capacity_factor_pct'] = merged['capacity_factor'] * 100
    
    # flag any suspicious values
    # capacity_factor should be between 0 and 1 (0-100%)
    # Values > 1 indicate data quality issues (generation > nameplate, which is impossible)
    suspicious = merged[merged['capacity_factor'] > 1.0]
    if not suspicious.empty:
        print(f"\n WARNING: {len(suspicious)} plants have generation > nameplate capacity!", file=sys.stderr)
        print("This indicates data quality issues (double-counting or mismatched plants):", file=sys.stderr)
        for _, row in suspicious.iterrows():
            print(f"  - {row.get('plantName_gen', 'Unknown')}: {row['generation_mw_avg']:.1f} MW avg > {row['nameplate_capacity_mw']:.1f} MW nameplate", file=sys.stderr)

    # Save merged outputs
    merged.to_json('merged.json', orient='records', force_ascii=False, indent=2)
    merged.to_csv('merged.csv', index=False)
    
    # create GeoJSON output for mapping
    geojson_features = []
    for _, row in merged.iterrows():
        lat = row.get('latitude')
        lon = row.get('longitude')
        # Only include if we have valid coordinates
        if pd.notna(lat) and pd.notna(lon):
            try:
                lat = float(lat)
                lon = float(lon)
                # convert properties to JSON-serializable types
                properties = {}
                for k, v in row.items():
                    if k not in ['latitude', 'longitude']:
                        if pd.isna(v):
                            properties[k] = None
                        elif isinstance(v, (pd.Timestamp, pd.Period)):
                            properties[k] = str(v)
                        elif isinstance(v, (int, float, str, bool)):
                            properties[k] = v
                        else:
                            # convert numpy types to Python native types
                            try:
                                properties[k] = v.item() if hasattr(v, 'item') else v
                            except (AttributeError, ValueError):
                                properties[k] = str(v)
                
                feature = {
                    "type": "Feature",
                    "geometry": {
                        "type": "Point",
                        "coordinates": [lon, lat]
                    },
                    "properties": properties
                }
                geojson_features.append(feature)
            except (ValueError, TypeError):
                continue
    
    geojson = {
        "type": "FeatureCollection",
        "features": geojson_features
    }
    
    with open('merged.geojson', 'w', encoding='utf-8') as f:
        json.dump(geojson, f, ensure_ascii=False, indent=2)
    
    
    print(f"Wrote output.json (raw), merged.json and merged.csv — rows: {len(merged)}")
    print(f"Wrote merged.geojson — features: {len(geojson_features)}")
    
    # print summary statistics
    valid_cf = merged['capacity_factor'].dropna()
    if not valid_cf.empty:
        print("\n Capacity Factor Statistics:")
        print(f"   Mean: {valid_cf.mean()*100:.1f}%")
        print(f"   Median: {valid_cf.median()*100:.1f}%")
        print(f"   Min: {valid_cf.min()*100:.1f}%")
        print(f"   Max: {valid_cf.max()*100:.1f}%")


if __name__ == '__main__':
    main()