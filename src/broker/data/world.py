"""Empresas de fuera de EE. UU. que cotizan en Nueva York, con su país y su sector.

Se compran en dólares y en el horario de Wall Street, así que el agente las opera igual que una
empresa del S&P 500. Son las que formaban los índices BNY Mellon de 100 ADR de países
desarrollados, 50 de emergentes y 50 de Asia el 30 de septiembre de 2014, según el informe de los
fondos BLDRS a la SEC:
https://www.sec.gov/Archives/edgar/data/1169717/000110465915004814/a15-1377_1485bpos.htm

La lista es de 2014 a propósito. Con una de hoy, el backtest solo vería a las que han triunfado
desde entonces. Los tickers son los actuales de Yahoo.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class WorldCompany:
    """Una empresa extranjera con acciones en EE. UU."""

    ticker: str
    name: str
    country: str
    sector: str  # con los mismos nombres que los sectores del S&P 500


_TECH = "Information Technology"
_HEALTH = "Health Care"
_BANKS = "Financials"
_ENERGY = "Energy"
_MATERIALS = "Materials"
_STAPLES = "Consumer Staples"
_CONSUMER = "Consumer Discretionary"
_COMMS = "Communication Services"
_INDUSTRY = "Industrials"
_UTILITIES = "Utilities"

_ROWS: dict[str, list[tuple[str, str, str]]] = {
    "Reino Unido": [
        ("HSBC", "HSBC", _BANKS),
        ("SHEL", "Shell", _ENERGY),
        ("BP", "BP", _ENERGY),
        ("GSK", "GSK", _HEALTH),
        ("BTI", "British American Tobacco", _STAPLES),
        ("AZN", "AstraZeneca", _HEALTH),
        ("VOD", "Vodafone", _COMMS),
        ("DEO", "Diageo", _STAPLES),
        ("UL", "Unilever", _STAPLES),
        ("LYG", "Lloyds", _BANKS),
        ("RIO", "Rio Tinto", _MATERIALS),
        ("PUK", "Prudential", _BANKS),
        ("BCS", "Barclays", _BANKS),
        ("NGG", "National Grid", _UTILITIES),
        ("WPP", "WPP", _COMMS),
        ("RELX", "RELX", _INDUSTRY),
        ("PSO", "Pearson", _CONSUMER),
        ("SNN", "Smith & Nephew", _HEALTH),
        ("IHG", "InterContinental Hotels", _CONSUMER),
        ("NWG", "NatWest", _BANKS),
        ("BTGOF", "BT", _COMMS),
        ("AVVIY", "Aviva", _BANKS),
    ],
    "Japón": [
        ("TM", "Toyota", _CONSUMER),
        ("MUFG", "Mitsubishi UFJ", _BANKS),
        ("HMC", "Honda", _CONSUMER),
        ("SMFG", "Sumitomo Mitsui", _BANKS),
        ("MFG", "Mizuho", _BANKS),
        ("CAJPY", "Canon", _TECH),
        ("NTTYY", "NTT", _COMMS),
        ("NMR", "Nomura", _BANKS),
        ("SONY", "Sony", _CONSUMER),
        ("NJDCY", "Nidec", _INDUSTRY),
        ("KYOCF", "Kyocera", _TECH),
    ],
    "Suiza": [
        ("NVS", "Novartis", _HEALTH),
        ("UBS", "UBS", _BANKS),
        ("ABBNY", "ABB", _INDUSTRY),
        ("STM", "STMicroelectronics", _TECH),
        ("LOGI", "Logitech", _TECH),
    ],
    "Francia": [
        ("TTE", "TotalEnergies", _ENERGY),
        ("SNY", "Sanofi", _HEALTH),
        ("ORANY", "Orange", _COMMS),
        ("VEOEY", "Veolia", _UTILITIES),
        ("CRTO", "Criteo", _COMMS),
    ],
    "España": [
        ("SAN", "Santander", _BANKS),
        ("BBVA", "BBVA", _BANKS),
        ("TEFOF", "Telefónica", _COMMS),
        ("GRFS", "Grifols", _HEALTH),
    ],
    "Alemania": [
        ("SAP", "SAP", _TECH),
        ("DB", "Deutsche Bank", _BANKS),
        ("FMS", "Fresenius Medical Care", _HEALTH),
    ],
    "Países Bajos": [
        ("ING", "ING", _BANKS),
        ("ASML", "ASML", _TECH),
        ("PHG", "Philips", _HEALTH),
        ("AEG", "Aegon", _BANKS),
    ],
    "Italia": [("E", "Eni", _ENERGY), ("TIIAY", "Telecom Italia", _COMMS)],
    "Dinamarca": [("NVO", "Novo Nordisk", _HEALTH)],
    "Bélgica": [("BUD", "AB InBev", _STAPLES)],
    "Suecia": [("ERIC", "Ericsson", _TECH)],
    "Finlandia": [("NOK", "Nokia", _TECH)],
    "Noruega": [("EQNR", "Equinor", _ENERGY), ("MHGVY", "Mowi", _STAPLES)],
    "Irlanda": [
        ("CRH", "CRH", _MATERIALS),
        ("RYAAY", "Ryanair", _INDUSTRY),
        ("AMRN", "Amarin", _HEALTH),
    ],
    "Luxemburgo": [("MT", "ArcelorMittal", _MATERIALS), ("TS", "Tenaris", _ENERGY)],
    "Australia": [("BHP", "BHP", _MATERIALS), ("WEBNF", "Westpac", _BANKS)],
    "Israel": [("TEVA", "Teva", _HEALTH), ("NICE", "NICE", _TECH)],
    "Hong Kong": [("MLCO", "Melco Resorts", _CONSUMER)],
    "China": [
        ("BIDU", "Baidu", _COMMS),
        ("TCOM", "Trip.com", _CONSUMER),
        ("NTES", "NetEase", _COMMS),
        ("VIPS", "Vipshop", _CONSUMER),
    ],
    "Taiwán": [
        ("TSM", "TSMC", _TECH),
        ("CHT", "Chunghwa Telecom", _COMMS),
        ("ASX", "ASE Technology", _TECH),
        ("UMC", "UMC", _TECH),
    ],
    "Corea del Sur": [
        ("PKX", "POSCO", _MATERIALS),
        ("SHG", "Shinhan", _BANKS),
        ("KB", "KB Financial", _BANKS),
        ("KEP", "Korea Electric Power", _UTILITIES),
        ("SKM", "SK Telecom", _COMMS),
        ("LPL", "LG Display", _TECH),
        ("KT", "KT", _COMMS),
    ],
    "India": [
        ("INFY", "Infosys", _TECH),
        ("HDB", "HDFC Bank", _BANKS),
        ("IBN", "ICICI Bank", _BANKS),
        ("WIT", "Wipro", _TECH),
        ("RDY", "Dr. Reddy's", _HEALTH),
    ],
    "Indonesia": [("TLK", "Telkom Indonesia", _COMMS)],
    "Filipinas": [("PHI", "PLDT", _COMMS)],
    "Sudáfrica": [("SSL", "Sasol", _MATERIALS), ("AU", "AngloGold Ashanti", _MATERIALS)],
    "Brasil": [
        ("ITUB", "Itaú", _BANKS),
        ("BBD", "Bradesco", _BANKS),
        ("ABEV", "Ambev", _STAPLES),
        ("PBR", "Petrobras", _ENERGY),
        ("VALE", "Vale", _MATERIALS),
        ("UGP", "Ultrapar", _ENERGY),
        ("EMBJ", "Embraer", _INDUSTRY),
        ("VIV", "Telefônica Brasil", _COMMS),
    ],
    "México": [
        ("AMX", "América Móvil", _COMMS),
        ("CX", "Cemex", _MATERIALS),
        ("TV", "Televisa", _COMMS),
        ("FMX", "FEMSA", _STAPLES),
    ],
    "Colombia": [("EC", "Ecopetrol", _ENERGY), ("CIB", "Bancolombia", _BANKS)],
    "Argentina": [("YPF", "YPF", _ENERGY)],
    "Chile": [("ENIC", "Enel Chile", _UTILITIES)],
}

WORLD: dict[str, WorldCompany] = {
    ticker: WorldCompany(ticker, name, country, sector)
    for country, rows in _ROWS.items()
    for ticker, name, sector in rows
}

# Estaban en la lista de 2014 y ya no cotizan en EE. UU. (compradas, quebradas o retiradas). No hay
# precios suyos, así que el backtest no las ve: es el sesgo que queda.
MISSING: tuple[str, ...] = (
    *("Shire", "Credit Suisse", "Syngenta", "NTT DoCoMo", "ARM", "Carnival plc", "BRF"),
    *("Pão de Açúcar", "Trinity Biotech"),
    *("Bank of Ireland", "Alcatel-Lucent", "Luxottica", "Delhaize", "Randgold", "CSR", "Aixtron"),
    *("National Bank of Greece", "GW Pharmaceuticals", "Portugal Telecom", "Flamel"),
    *("China Mobile Games", "China Mobile", "CNOOC", "PetroChina", "Sinopec", "China Life"),
    *("China Telecom", "China Unicom", "Huaneng Power", "Qihoo 360", "Tata Motors"),
    *("Mobile TeleSystems", "Sesa Sterlite", "Siliconware", "AU Optronics"),
)
