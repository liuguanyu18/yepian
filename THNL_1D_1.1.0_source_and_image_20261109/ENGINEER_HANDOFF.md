# THNL 1D source and image handoff

> Chinese version: [交付给工程师说明.md](交付给工程师说明.md). Version, image tag and contract fingerprint are authoritative in [VERSION.md](VERSION.md). Documentation index: [docs/README.md](docs/README.md).

This is the complete source and Docker image release validated on 2026-11-09.

- Platform release: `1.1.0-independent`
- Docker image: `thnl:1.5-p0`
- Image archive: `THNL/image/thnl_bo_1.5_contract_fixed.tar`
- Evaluator contract: `1d_design_input v1`
- Contract SHA-256: `560720d8034b3ea25bd2e4308e89d5e824bde6c8830cddfb3e796675644d4b79`
- Local extension (added 2026-12-21): `Phase2/` — phase-2 analysis service + nine-tool chain (Windows `:8081`); `deploy/` scripts do not yet provision Phase2 or the :8081 tunnel, see the deployment manual Phase2 section.

Replace the source, image, Windows Evaluator, WebUI and deployment files as one release. Do not combine this release with `thnl:1.0` or `thnl:1.4`. Restart all services after replacement.

Load the image with:

```bash
docker load -i THNL/image/thnl_bo_1.5_contract_fixed.tar
docker image inspect thnl:1.5-p0
```

Verify critical files with `PACKAGE_CHECKSUMS_SHA256.txt`. Real model credentials are intentionally excluded and must be configured by the deployment owner.
