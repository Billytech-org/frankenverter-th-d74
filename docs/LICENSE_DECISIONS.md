# The licence has a name but no text, and only the owner can supply it

`docs/PREPUB_AUDIT.md` lists this as a must-fix: **over 100 files carry
`SPDX-License-Identifier: LicenseRef-BICAT-Proprietary` and there is no `LICENSE` file anywhere in the
repository.** A `LicenseRef-` identifier means "a licence not on the SPDX list, whose text travels with the
project" - so right now every one of those headers points at a document that does not exist. Published as-is, the
repository would grant nobody anything while appearing to reference terms.

**This file is not a licence and must not be treated as one.** It is the list of decisions a licence needs, with
the parts that are already settled separated from the parts that are not. The unsettled parts are the owner's to
choose, and the liability ones are worth a lawyer's hour, because this project's whole distribution model is
users patching firmware they supply themselves.

## Already settled, recorded elsewhere in this repo

| Fact | Where it is recorded |
|---|---|
| Copyright holder: Billy G. Alexander, 2026 | the SPDX headers themselves |
| The repo's own code stays proprietary; **three headers are never published** (`franken/vox_ambe2.h`, `vox_ambe2_enc.h`, `vox_ambe2_tab.h`) | `docs/PUBLIC.md` |
| `third_party/mbelib-neo`, `src/fv_voc_neo.c`, `host/fv_*net.c` ship under **their own GPL-2.0-or-later**, host-side only, never linked into a radio image | `docs/PUBLIC.md` |
| The radio image links only `src/fv_voc_own.c`, which contains no third-party code - the GPL entanglement was engineered away months ago | `docs/PUBLIC.md`, after the owner's correction |
| US **8,359,197** is **Active**, adjusted expiry **2028-05-20**. A clean-room rewrite defeats copyright, **not** a patent | `docs/PUBLIC.md` |
| `vox_imbe_enc.h` also cites US **5,715,365** alongside 5,517,511; 5,715,365's status is **unverified** | `docs/PREPUB_AUDIT.md` |
| Nobody on this project reads OpenD74's source; attribution is paid in prose | `docs/CLEANROOM.md`, `docs/PRIOR_ART_OPEND74.md` |
| The web patcher runs client-side only, never receives firmware, and carries three distinct waivers | `docs/WEBPATCH.md` |

## Not settled - each of these changes what the licence says

1. **What may a recipient actually do?** Read only; read and build for themselves; build and run on their own
   radio; redistribute unmodified; redistribute modified. These are five different licences. The project is
   published to be *used*, which argues for at least "build and run on your own radio", but that is a choice, not
   an inference.
2. **Commercial use.** Permitted, forbidden, or permitted with a separate agreement. Note that a flat ban is
   awkward next to the GPL-2.0-or-later components, which cannot be restricted that way - so the boundary must
   fall on this project's own code, and the licence has to say which files those are.
3. **Patent.** Whether to grant any patent licence (the owner holds none to grant here), and - more importantly -
   whether to state plainly that **8,359,197 runs until 2028-05-20 and that a recipient's use of AMBE+2 is their
   own affair in their own jurisdiction.** `docs/PUBLIC.md` already takes this position; the licence should say it
   in operative language, not leave it in a design document.
4. **Warranty and liability.** Non-negotiable in substance - an "as is", no-warranty, no-liability clause - but
   the wording matters because the artefact modifies a transceiver's firmware. `docs/WEBPATCH.md` already records
   the honest framing: **waivers are risk reduction, not immunity.**
5. **Call sign and identity obligations.** This firmware transmits. Whether the licence says anything about the
   recipient operating lawfully under their own licence and their own IDs - the NXDN NNNN incident, where the
   radio went out as `N0OTHR`, is the concrete argument that it should.
6. **Trademark.** Kenwood and TH-D74 are Kenwood's. The licence should disclaim any association, and the README
   should too.

## Two mechanical fixes that need no decision

- **`README.md` line 7 still reads "Private. … Do not publish it"**, and its Licensing section carries the GPL
  analysis `docs/PUBLIC.md` explicitly retracted. Both are accurate *today* and both must change at publication.
- Whatever text is chosen, the file must be named so the `LicenseRef-` headers resolve to it, and
  `docs/PREPUB_AUDIT.md`'s corresponding check should be re-run rather than ticked.

## The order this happens in

The audit's conclusion is that **publication cannot come from this repository at all** - the AMBE+2 headers are
in `origin/main`'s tree and were pushed 18+ times, and GitHub keeps unreachable objects fetchable by SHA. So the
licence text is needed *for the fresh repository*, and there is no point writing it into this one beyond the
decisions above. That also means there is no deadline pressure here: nothing is published, the remote is private
with 0 forks, and the owner's own gate is "after we've refreshed the radio".


## Settled 2026-12-20: third-party call-sign data

The caller-id call-sign table is built from RadioID.net's published list, whose terms forbid re-publishing it. **The
owner's decision: each user supplies the RadioID data themselves.** Nothing public carries the table, the raw export,
or any derived file; the build (and later the web patcher) asks for the user's own download and generates the table
locally. Personal-use images built by the owner keep the table and are never published.

## Owner's answers, 2026-12-20/21 (four of the six; drafted into the publication tree's LICENSE for review)

1. **Rights:** read, build, install and run on transceivers the recipient owns, modify for that, send changes back
   (contributions); no redistribution of builds; modified versions not redistributed except as contributions.
2. **Commercial:** not without the copyright holder's written permission (separate agreement).
3. **Patent:** not asked; the draft uses the audit default — no patent licence granted, AMBE+2 US 8,359,197 notice.
4. **Warranty/liability:** standard "as is", no warranty, no liability, worded for firmware that modifies a radio.
5. **Operator obligations:** a licence CONDITION — licensed operator, own call sign and registered IDs, local rules.
6. **Trademark:** standard JVCKENWOOD disclaimer, no affiliation.

## Owner's decisions, 2026-12-22 (release)

* **LICENSE approved as drafted** (FrankenVerter Personal-Use Licence 1.0); only the "DRAFT" line comes out.
* **Distribution: the web patcher on billytech.org plus the source on GitHub.** Preview before deploy.
* Every user must accept a **4th waiver: the install is their own responsibility** (owner: "make sure everyone
  agrees they take all responsibility for their own install"), plus the licence.
* Donation ask (existing Ko-fi) and a Merry Christmas message on the TH-D74 page.
* **GitHub vs the site:** billytech.org's deploy refuses the private GitHub account's name (kept private on purpose), so
  the site cannot link a repo under that account. Proposed: a GitHub organization for the public repo; the owner
  creates it in the GitHub web UI (the API cannot create one). Until then the site shows no source link.
* Checklist defaults taken under "approve": branch b-mode; copyright "Billy G. Alexander" (already public on the
  site); commit author neutral; Alabama defaults kept (public BrandMeister TGs / YSF rooms); fvflag per-country counts
  kept (aggregate public statistics). **US 5,715,365:** issued 1998-02-03 on a 1994 filing, so expired by 2015 under
  either the 17-from-grant or 20-from-filing term.
* **Patent (AMBE+2, US 8,359,197):** shipped with the patent named, per the 2026-12-21 decision; an attorney's opinion
  was recommended and has not been obtained.

