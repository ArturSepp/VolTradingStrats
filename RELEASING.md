# Release checks

*Author [Artur Sepp](https://github.com/ArturSepp) · [Repository guide](README.md) · [CITATION.cff](CITATION.cff)*

This development version is for local testing. Verify the MIT licence for the original work, the contributor credits and third-party notices. Publication requires separate approval of the exact source revision, file list, destination and distribution hashes.

1. Verify source provenance and references. Review documentation, examples, fixtures and attribution with the owner.
2. Use a dedicated Python 3.12 environment. Run the offline tests and a strict Sphinx build.
3. Inspect the source archive against `tools/inventory.json` before building the wheel from that archive. Run `python tools/verify_distribution.py DIST_DIRECTORY`.
4. Install in clean environments, exercise all examples offline, review runtime licences and verify installed sources against the wheel.
5. Stop on any unresolved finding. Never publish this private build. A public version requires new metadata, reviewed URLs, notices, history and independent verification.
