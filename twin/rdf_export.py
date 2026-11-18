"""
Export the twin state as an RDF knowledge graph, using standard ontologies:
- SOSA (W3C Sensor, Observation, Sample, and Actuator ontology) for stations,
  sensors, observed properties and observations
- WGS84 Geo for the station locations
- our own small vocabulary (tw:) for what SOSA does not cover:
  station types, neighbours, wind relations, AQI and the state machines
"""
from rdflib import RDF, RDFS, OWL, XSD, Graph, Literal, Namespace

SOSA = Namespace("http://www.w3.org/ns/sosa/")
GEO = Namespace("http://www.w3.org/2003/01/geo/wgs84_pos#")
TW = Namespace("http://example.org/taipei-twin#")

STATION_CLASS = {"GeneralStation", "TrafficStation", "BackgroundStation"}


def ontology(g):
    """The schema (TBox): our classes and properties, linked to SOSA."""
    g.add((TW.Station, RDF.type, OWL.Class))
    g.add((TW.Station, RDFS.subClassOf, SOSA.Platform))      # a station is a platform that hosts sensors
    for c in STATION_CLASS:
        g.add((TW[c], RDF.type, OWL.Class))
        g.add((TW[c], RDFS.subClassOf, TW.Station))

    g.add((TW.neighbourOf, RDF.type, OWL.SymmetricProperty))
    g.add((TW.upwindOf, RDF.type, OWL.ObjectProperty))
    g.add((TW.upwindOf, RDFS.subPropertyOf, TW.neighbourOf))
    g.add((TW.mainPollutant, RDF.type, OWL.ObjectProperty))
    for p in ["aqi", "level", "episodeState", "sensorStatus", "upwindAlert",
              "windSpeed", "windDirection", "forecastPM25", "forecastWarning"]:
        g.add((TW[p], RDF.type, OWL.DatatypeProperty))


def to_rdf(twin):
    """Turn the current twin state into an RDF graph."""
    g = Graph()
    g.bind("sosa", SOSA)
    g.bind("geo", GEO, override=True, replace=True)
    g.bind("tw", TW)
    g.bind("owl", OWL)
    ontology(g)
    kg = twin.graph

    # Observable properties (PM2.5, O3, ...)
    for node, d in kg.nodes(data=True):
        if d.get("kind") == "property":
            g.add((TW[node.replace(".", "")], RDF.type, SOSA.ObservableProperty))

    # Stations: class, location and derived state
    for st in twin.stations:
        d = kg.nodes[st]
        s = TW[st]
        cls = next(o for _, o, rel in kg.out_edges(st, keys=True) if rel == "type")
        g.add((s, RDF.type, TW[cls]))
        g.add((s, GEO.lat, Literal(d["latitude"], datatype=XSD.decimal)))
        g.add((s, GEO.long, Literal(d["longitude"], datatype=XSD.decimal)))
        if d["aqi"] is not None:
            g.add((s, TW.aqi, Literal(d["aqi"], datatype=XSD.integer)))
            g.add((s, TW.level, Literal(d["level"])))
        if d["main_pollutant"]:
            g.add((s, TW.mainPollutant, TW[d["main_pollutant"].replace(".", "")]))
        g.add((s, TW.episodeState, Literal(d["episode"])))
        g.add((s, TW.upwindAlert, Literal(d["upwind_alert"])))
        if d.get("forecast_pm25") is not None:
            g.add((s, TW.forecastPM25, Literal(d["forecast_pm25"], datatype=XSD.decimal)))
            g.add((s, TW.forecastWarning, Literal(d["forecast_warning"])))
        if d["wind_speed"] is not None:
            g.add((s, TW.windSpeed, Literal(d["wind_speed"], datatype=XSD.decimal)))
            g.add((s, TW.windDirection, Literal(d["wind_dir"], datatype=XSD.decimal)))

    # Relations between stations and sensors
    for a, b, rel in kg.edges(keys=True):
        if rel == "hasSensor":
            g.add((TW[a], SOSA.hosts, TW[b]))
        elif rel == "neighbourOf":
            g.add((TW[a], TW.neighbourOf, TW[b]))
        elif rel == "upwindOf":
            g.add((TW[a], TW.upwindOf, TW[b]))

    # Sensors: what they observe, their status and their latest observation
    for s in twin.sensors:
        d = kg.nodes[s]
        sensor = TW[s]
        g.add((sensor, RDF.type, SOSA.Sensor))
        prop = next(o for _, o, rel in kg.out_edges(s, keys=True) if rel == "observes")
        g.add((sensor, SOSA.observes, TW[prop.replace(".", "")]))
        g.add((sensor, TW.sensorStatus, Literal(d["status"])))
        if d["value"] is not None:
            obs = TW[f"obs_{s}"]
            g.add((obs, RDF.type, SOSA.Observation))
            g.add((obs, SOSA.madeBySensor, sensor))
            g.add((obs, SOSA.observedProperty, TW[prop.replace(".", "")]))
            g.add((obs, SOSA.hasSimpleResult, Literal(d["value"], datatype=XSD.decimal)))
            g.add((obs, SOSA.resultTime, Literal(d["time"], datatype=XSD.dateTime)))
    return g


# Example questions to the knowledge graph, in SPARQL
QUERY_EPISODES = """
SELECT ?station ?aqi ?pollutant WHERE {
    ?station a/rdfs:subClassOf* tw:Station ;
             tw:episodeState "Episode" ;
             tw:aqi ?aqi ;
             tw:mainPollutant ?pollutant .
} ORDER BY DESC(?aqi)
"""

QUERY_DOWNWIND = """
SELECT ?polluted ?downwind WHERE {
    ?polluted tw:upwindOf ?downwind ;
              tw:aqi ?aqi .
    FILTER(?aqi > 100)
}
"""