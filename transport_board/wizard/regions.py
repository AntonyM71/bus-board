"""Which BODS timetable region an address is in, from Nominatim's address fields."""

REGIONS = {
    "north_east": "North East",
    "north_west": "North West",
    "yorkshire": "Yorkshire and the Humber",
    "east_midlands": "East Midlands",
    "west_midlands": "West Midlands",
    "east_anglia": "East of England",
    "south_east": "South East",
    "south_west": "South West",
    "london": "London",
}

# ponytail: English ISO 3166-2:GB codes (counties, unitaries, metropolitan and London
# boroughs), each under the ONS region it belongs to. A code missing here falls through
# to the labels below, then to asking; add new authorities when ISO gives them codes.
_CODES = {
    "north_east": "DAL DUR GAT HPL MDB NBL NET NTY RCC SND STT STY",
    "north_west": "BBD BOL BPL BUR CHE CHW CMA HAL KWL LAN LIV MAN OLD RCH SFT SHN SKP SLF TAM "
                  "TRF WGN WRL WRT",
    "yorkshire": "BNS BRD CLD DNC ERY KHL KIR LDS NEL NLN NYK ROT SHF WKF YOR",
    "east_midlands": "DBY DER LCE LEC LIN NGM NNH NTH NTT RUT WNH",
    "west_midlands": "BIR COV DUD HEF SAW SHR SOL STE STS TFW WAR WLL WLV WOR",
    "east_anglia": "BDF CAM CBF ESS HRT LUT NFK PTE SFK SOS THR",
    "south_east": "BKM BNH BRC ESX HAM IOW KEN MDW MIK OXF POR RDG SLG SRY STH WBK WNM WOK WSX",
    "south_west": "BAS BCP BMH BST CON DEV DOR GLS IOS NSM PLY POL SGC SOM SWD TOB WIL",
    "london": "BDG BEN BEX BNE BRY CMD CRY EAL ENF GRE HAV HCK HIL HMF HNS HRW HRY ISL KEC KTT "
              "LBH LEW LND MRT NWM RDB RIC STN SWK TWH WFT WND WSM",
}
BY_CODE = {f"GB-{code}": region for region, codes in _CODES.items() for code in codes.split()}

# Names Nominatim puts in state_district or county when it gives no code we know.
BY_LABEL = {label.lower(): name for name, label in REGIONS.items()} | {
    "greater london": "london",
    "tyne and wear": "north_east",
    "greater manchester": "north_west",
    "liverpool city region": "north_west",
    "cumberland": "north_west",
    "westmorland and furness": "north_west",
    "west yorkshire": "yorkshire",
    "south yorkshire": "yorkshire",
    "york and north yorkshire": "yorkshire",
    "hull and east yorkshire": "yorkshire",
    "west of england": "south_west",
}


def region_for(address: dict) -> str | None:
    for key in ("ISO3166-2-lvl8", "ISO3166-2-lvl6"):
        if address.get(key) in BY_CODE:
            return BY_CODE[address[key]]
    for key in ("state_district", "county"):
        if (address.get(key) or "").lower() in BY_LABEL:
            return BY_LABEL[address[key].lower()]
    return None
