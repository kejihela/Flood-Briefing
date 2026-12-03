"""floodbrief: source-grounded flood briefings for Alabama river gauges.

Modules
-------
ingestion   download raw data from NWPS, USGS and IEM (with a provenance manifest)
curation    normalise units/time zones into tidy tables and run quality checks
features    compute briefing features at an "as-of" time
scenarios   build historical and synthetic (stale / missing / conflicting) scenarios
retrieval   turn source records into retrievable units and index them (BM25)
generation  the template baseline and the retrieval-augmented LLM generator
evaluation  claim-level fact checking, stress-flag detection, comprehension checks
"""
__version__ = "0.1.0"
