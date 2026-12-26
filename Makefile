# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
# Host build of the FrankenVerter engine. `make` builds mbelib-neo (third_party, GPL-2.0-or-later) and build/fv_host.
B      := build
CFLAGS := -O2 -g -std=gnu11 -Wall -Wextra -Wno-unused-function -Wno-unused-parameter
MBE    := $(B)/mbe/libmbe-neo.a
MBEINC := -Ithird_party/mbelib-neo/include -I$(B)/mbe/include

# The clean-room AMBE+2 coder (franken/vox_ambe2*.h) implements US 8,359,197 (in force until 2028-05-20,
# docs/PUBLIC.md). `make FV_NO_AMBE2=1`, or deleting the three headers, builds without it: the radio-side back end
# (fv_voc_own.c) then carries IMBE and Codec 2 only.
ifneq ($(FV_NO_AMBE2)$(wildcard franken/vox_ambe2.h),franken/vox_ambe2.h)
CFLAGS   += -DFV_NO_AMBE2=1
PERMDEPS :=
else
PERMDEPS := franken/vox_ambe2.h
endif

all: $(B)/fv_host $(B)/fv_ysfnet $(B)/fv_dvnet

$(MBE):
	cmake -S third_party/mbelib-neo -B $(B)/mbe -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF \
	  -DMBELIB_BUILD_BENCHMARKS=OFF -DMBELIB_BUILD_DOCS=OFF -DMBELIB_BUILD_EXAMPLES=OFF -DMBELIB_BUILD_TESTS=OFF \
	  -DMBELIB_BUILD_TOOLS=OFF -DMBELIB_ENABLE_NATIVE=OFF >/dev/null
	cmake --build $(B)/mbe -j8 >/dev/null

# src/fv_perm.h is committed. Regenerating it needs the AMBE+2 headers, so the rule exists only when they do.
ifneq ($(PERMDEPS),)
src/fv_perm.h: tools/mkperm.c $(PERMDEPS) franken/vox_imbe.h | $(MBE)
	$(CC) -O1 -w $(MBEINC) $< $(MBE) -lm -o $(B)/mkperm && $(B)/mkperm > $@.tmp && mv $@.tmp $@
endif

src/fv_taps.h: tools/mktaps.py
	python3 $<

HDRS := $(wildcard src/*.h franken/*.h)
$(B)/%.o: src/%.c $(HDRS) | $(MBE)
	@mkdir -p $(B)
	$(CC) $(CFLAGS) $(MBEINC) -c $< -o $@
$(B)/fv_host: host/fv_host.c $(B)/fv_voc_neo.o $(B)/fv_voc_own.o $(HDRS) $(MBE)
	$(CC) $(CFLAGS) $(MBEINC) host/fv_host.c $(B)/fv_voc_neo.o $(B)/fv_voc_own.o $(MBE) -lm -o $@

$(B)/fv_ysfnet: host/fv_ysfnet.c $(B)/fv_voc_neo.o $(B)/fv_voc_own.o $(HDRS) $(MBE)
	$(CC) $(CFLAGS) $(MBEINC) host/fv_ysfnet.c $(B)/fv_voc_neo.o $(B)/fv_voc_own.o $(MBE) -lm -o $@

$(B)/fv_dvnet: host/fv_dvnet.c $(B)/fv_voc_neo.o $(B)/fv_voc_own.o $(HDRS) $(MBE)
	$(CC) $(CFLAGS) $(MBEINC) host/fv_dvnet.c $(B)/fv_voc_neo.o $(B)/fv_voc_own.o $(MBE) -lm -o $@

$(B)/callok_test: tests/callok_test.c franken/dv_rx.h
	$(CC) $(CFLAGS) -o $@ $<

$(B)/route_test: tests/route_test.c src/fv_route.h src/fv_pick.h franken/dv_tx.h
	@mkdir -p $(B)
	$(CC) $(CFLAGS) $< -o $@
$(B)/pick_test: tests/pick_test.c src/fv_pick.h src/fv_route.h
	@mkdir -p $(B)
	$(CC) $(CFLAGS) $< -o $@
$(B)/txgate_test: tests/txgate_test.c src/fv_txgate.h
	@mkdir -p $(B)
	$(CC) $(CFLAGS) $< -o $@
$(B)/pocsag_test: tests/pocsag_test.c franken/dv_pocsag.h franken/dv_fec.h
	@mkdir -p $(B)
	$(CC) $(CFLAGS) $< -o $@
$(B)/cid_test: tests/cid_test.c src/fv_cid.h
	@mkdir -p $(B)
	$(CC) $(CFLAGS) $< -o $@
$(B)/cw_test: tests/cw_test.c src/fv_morse.h
	@mkdir -p $(B)
	$(CC) $(CFLAGS) $< -o $@

$(B)/cwtone_test: tests/cwtone_test.c franken/cw_tone.h src/fv_morse.h
	@mkdir -p $(B)
	$(CC) $(CFLAGS) $< -o $@ -lm

# the CW power floor (CW_TONE_FLOOR1, the D74 and D75 modules; TH-D75 night D17): built with it (must decode) and without
# (prints the fault)
$(B)/cwfloor_test: tests/cwfloor_test.c franken/cw_tone.h src/fv_cwrx.h src/fv_morse.h
	@mkdir -p $(B)
	$(CC) $(CFLAGS) -DCW_TONE_FLOOR1 $< -o $@ -lm
	$(CC) $(CFLAGS) $< -o $@0 -lm

$(B)/cwtx_test: tests/cwtx_test.c franken/cw_key.h franken/cw_tone.h src/fv_cwtx.h src/fv_cwrx.h src/fv_morse.h
	@mkdir -p $(B)
	$(CC) $(CFLAGS) $< -o $@ -lm

$(B)/cwpub_test: tests/cwpub_test.c franken/cw_tone.h src/fv_cwrx.h src/fv_morse.h src/fv_pick.h
	@mkdir -p $(B)
	$(CC) $(CFLAGS) $< -o $@ -lm

$(B)/cwarm_test: tests/cwarm_test.c arm/patch/fv_cw.c franken/cw_tone.h src/fv_cwrx.h src/fv_morse.h src/fv_pick.h
	@mkdir -p $(B)
	$(CC) $(CFLAGS) $< -o $@ -lm

$(B)/cwline_test: tests/cwline_test.c arm/patch/fv_cwline.c arm/patch/fv_cwfont_data.h
	@mkdir -p $(B)
	$(CC) $(CFLAGS) $< -o $@

# The caller's country beside the badge, compiled from arm/patch/fv_flag.c itself (caller ID layer 3 step c).
$(B)/flag_test: tests/flag_test.c arm/patch/fv_flag.c arm/patch/fv_flag_data.h src/fv_cid.h src/fv_pick.h
	@mkdir -p $(B)
	$(CC) $(CFLAGS) $< -o $@

# The caller's call sign into MY (caller ID layer 3 step d), compiled from arm/patch/fv_csign.c and src/fv_csb.h
# against a table generated from the synthetic fixture. `make test` also runs it against the real table when YOUR
# OWN RadioID download is present (build/cid/raw/user.csv, and build/cid/raw/nxdn.csv for NXDN; see README "Caller
# ID call signs") - every one of its records. No RadioID data is distributed with this project.
$(B)/cs/fv_cs_data.h: tools/fvcs.py tools/fvflag.py tests/data/cs_fixture.csv tests/data/nxdn_fixture.csv
	@mkdir -p $(B)/cs
	python3 tools/fvcs.py tests/data/cs_fixture.csv $@ tests/data/nxdn_fixture.csv && \
	  python3 tools/fvcs.py --dump tests/data/cs_fixture.csv $(B)/cs/expect.txt && \
	  python3 tools/fvcs.py --dump-nx tests/data/nxdn_fixture.csv $(B)/cs/expect_nx.txt
$(B)/cs_test: tests/cs_test.c arm/patch/fv_csign.c src/fv_csb.h src/fv_pick.h src/fv_dstar.h $(B)/cs/fv_cs_data.h
	$(CC) $(CFLAGS) -I$(B)/cs $< -o $@
cs-real: tests/cs_test.c arm/patch/fv_csign.c src/fv_csb.h tools/fvcs.py
	@if [ -f $(B)/cid/raw/user.csv ]; then mkdir -p $(B)/cs-real && \
	  NX=tests/data/nxdn_fixture.csv; [ -f $(B)/cid/raw/nxdn.csv ] && NX=$(B)/cid/raw/nxdn.csv; \
	  python3 tools/fvcs.py $(B)/cid/raw/user.csv $(B)/cs-real/fv_cs_data.h $$NX >/dev/null && \
	  python3 tools/fvcs.py --dump $(B)/cid/raw/user.csv $(B)/cs-real/expect.txt && \
	  python3 tools/fvcs.py --dump-nx $$NX $(B)/cs-real/expect_nx.txt && \
	  $(CC) $(CFLAGS) -I$(B)/cs-real tests/cs_test.c -o $(B)/cs_test_real && \
	  $(B)/cs_test_real $(B)/cs-real/expect.txt $(B)/cs-real/expect_nx.txt; \
	else echo "cs-real: SKIPPED - no $(B)/cid/raw/user.csv (your own RadioID download, see README), the real call sign table was not checked"; fi

# The microSD QSO log: the LINE against a file the radio wrote (sdline_test), and the MESSAGE the radio posts
# to the file task, compiled from arm/patch/fv_sd.c itself (sdpost_test).
$(B)/sdline_test: tests/sdline_test.c src/fv_qso.h src/fv_pick.h tests/data/qso_stock_line.tsv
	@mkdir -p $(B)
	$(CC) $(CFLAGS) $< -o $@

$(B)/sdpost_test: tests/sdpost_test.c arm/patch/fv_sd.c src/fv_qso.h src/fv_pick.h
	@mkdir -p $(B)
	$(CC) $(CFLAGS) $< -o $@

# The destination picker's favourites block (src/fv_fav.h, docs/DESTINATIONS.md section 7). Its --dump mode is the
# C decoder tests/test_fvfav.py runs tools/fvfav.py's blocks through.
$(B)/fav_test: tests/fav_test.c src/fv_fav.h src/fv_pick.h
	@mkdir -p $(B)
	$(CC) $(CFLAGS) $< -o $@

# WIRES-X room control, host prototype only (franken/dv_wiresx.h, docs/WIRESX.md): message bytes against published
# examples, framing, the air coding round trip, reassembly with damaged frames, reply parsing.
$(B)/wiresx_test: tests/wiresx_test.c franken/dv_wiresx.h franken/dv_ysf.h franken/dv_fec.h
	@mkdir -p $(B)
	$(CC) $(CFLAGS) $< -o $@

$(B)/trim_test: tests/trim_test.c arm/patch/fv_trim.h src/fv_pick.h
	@mkdir -p $(B)
	$(CC) $(CFLAGS) -Isrc $< -o $@
$(B)/wxarm_test: tests/wxarm_test.c arm/patch/fv_wx.c src/fv_wx.h franken/dv_wiresx.h franken/dv_ysf.h
	@mkdir -p $(B)
	$(CC) $(CFLAGS) -Isrc $< -lm -o $@
$(B)/wxeng_test: tests/wxeng_test.c $(HDRS) | $(MBE)
	@mkdir -p $(B)
	$(CC) $(CFLAGS) $(MBEINC) $< -lm -o $@
$(B)/txframes_test: tests/txframes_test.c $(HDRS) | $(MBE)
	@mkdir -p $(B)
	$(CC) $(CFLAGS) $(MBEINC) $< -lm -o $@
$(B)/txrel_test: tests/txrel_test.c $(HDRS) | $(MBE)
	@mkdir -p $(B)
	$(CC) $(CFLAGS) $(MBEINC) $< -lm -o $@
$(B)/e5_test: tests/e5_test.c $(HDRS) | $(MBE)
	$(CC) $(CFLAGS) $(MBEINC) $< -lm -o $@
# air bits of a whole NXDN transmission, for third_party/mmdvm-nxdn to read back (tests/test_nxdn_ts1a.py)
$(B)/nxdn_dump: tests/nxdn_dump.c franken/dv_tx.h franken/dv_nxdn.h franken/dv_fec.h
	@mkdir -p $(B)
	$(CC) $(CFLAGS) -Ifranken $< -lm -o $@

# Sky Command II Commander core, host only until FV_SKYCMD is built into the ARM patch (src/fv_sky.h,
# design notes). tests/test_skycmd.py drives its --script mode against tools/skyrelay.py's Transporter.
$(B)/sky_test: tests/sky_test.c src/fv_sky.h src/fv_skycfg.h
	@mkdir -p $(B)
	$(CC) $(CFLAGS) $< -o $@

test: $(B)/fv_host $(B)/sky_test $(B)/callok_test $(B)/route_test $(B)/pick_test $(B)/txgate_test $(B)/pocsag_test $(B)/cid_test $(B)/cw_test $(B)/cwtone_test $(B)/cwfloor_test $(B)/cwtx_test $(B)/cwpub_test $(B)/cwarm_test $(B)/cwline_test $(B)/flag_test $(B)/cs_test $(B)/fav_test $(B)/wiresx_test $(B)/wxeng_test $(B)/wxarm_test $(B)/trim_test $(B)/sdline_test $(B)/sdpost_test $(B)/txframes_test $(B)/txrel_test $(B)/e5_test $(B)/nxdn_dump cross-check
	$(B)/callok_test
	$(B)/sky_test
	$(B)/route_test
	$(B)/pick_test
	$(B)/txgate_test
	$(B)/pocsag_test
	$(B)/cid_test
	$(B)/cw_test
	$(B)/cwtone_test
	$(B)/cwfloor_test
	$(B)/cwfloor_test0
	$(B)/cwpub_test
	$(B)/cwarm_test
	$(B)/cwline_test
	$(B)/flag_test
	$(B)/cs_test $(B)/cs/expect.txt $(B)/cs/expect_nx.txt
	$(MAKE) -s cs-real
	$(B)/cwtx_test
	$(B)/fav_test
	$(B)/wiresx_test
	$(B)/wxeng_test
	$(B)/wxarm_test
	$(B)/trim_test
	$(B)/sdline_test
	$(B)/sdpost_test
	$(B)/txframes_test
	$(B)/txrel_test
	$(B)/e5_test > $(B)/e5.log; st=$$?; tail -1 $(B)/e5.log; exit $$st
	tests/air_rx.sh $(B)/fv_host
	tests/selftest.sh
	python3 -m unittest discover -s tests -p 'test_*.py'

# fv_pick.h / fv_route.h / fv_cid.h are shared with the ARM patch (Thumb, no libc) and the DSP module (TI cgt): compile a probe
# that calls every public function with each compiler (the TI compiler only when it is installed).
CGT ?= /opt/ti/ti-cgt-c6000_8.5.0.LTS
cross-check: tests/xcheck.c src/fv_pick.h src/fv_route.h src/fv_cid.h
	@mkdir -p $(B)/xc
	arm-none-eabi-gcc -mthumb -mcpu=arm926ej-s -Os -mno-unaligned-access -ffreestanding -Wall -Wextra -Werror -I. -c $< -o $(B)/xc/xcheck_arm.o
	@# the ARM patch links without libc: only the compiler's helpers (division, Thumb-1 switch tables) may be undefined
	@u=$$(arm-none-eabi-nm -u $(B)/xc/xcheck_arm.o | awk '$$1 == "U" && $$2 !~ /^__aeabi_/ && $$2 !~ /^__gnu_thumb1_/ {print $$2}'); \
	  if [ -n "$$u" ]; then echo "cross-check: the ARM probe needs symbols the patch does not have:" $$u; exit 1; fi; \
	  echo "cross-check: ARM undefined symbols ok:" $$(arm-none-eabi-nm -u $(B)/xc/xcheck_arm.o | awk '{print $$2}')
	@if [ -x $(CGT)/bin/cl6x ]; then \
	  $(CGT)/bin/cl6x -mv6740 --abi=eabi --c99 --mem_model:data=far --preinclude=dsp/ti_compat.h -O3 --opt_for_speed=5 --fp_mode=relaxed -q \
	    --include_path=$(CGT)/include --diag_suppress=179,552,1311,238,191 -fr=$(B)/xc -fs=$(B)/xc -I. -c $< && echo "cross-check: cl6x ok"; \
	else echo "cross-check: cl6x not found at $(CGT), TI compile skipped"; fi

# The stock V1.11 firmware flash image and the TH-D74 emulator checkout are NOT part of this project: they are
# Kenwood's firmware and a separate (unpublished) emulator. Point TH / FLASH at your own copies.
TH      ?= ../TH-D74
FLASH   ?= $(TH)/emu/build/flash.k.bin
arm-patch:
	python3 tools/armbuild.py $(FLASH) arm/patch/hooks.json build/arm/patch

# The web patcher's payload (docs/WEBPATCH.md): the release DSP module (CW receiver build, AMBE+2 coder included
# unless FV_NO_AMBE2=1 - see docs/PUBLIC.md, *Patents*) and the ARM patch with an EMPTY call-sign table, then a
# provenance record and the copy into web/payload/. Run it from a clean tree: the record names the commit.
web-payload:
	FVCWRX=1 dsp/hook/build.sh
	env -u FV_SKYCMD FV_CS_CSV=none FV_NXDN_CSV=none python3 tools/armbuild.py $(FLASH) arm/patch/hooks.json build/arm/patch
	FV_SKYCMD=1 FV_CS_CSV=none FV_NXDN_CSV=none python3 tools/armbuild.py $(FLASH) arm/patch/hooks.json build/arm/patch-sky
	@mkdir -p build/web
	python3 tools/webrecord.py build/web/BUILD.json
	web/tools/sync-payload.sh

# part B emulator images (TH-D74 QEMU): the module in segment 2 of a copy of the emulator's flash (MY = N0CALL),
# full and receive-only; the call files and the YSF frame decoder the emulator tests (tests/emu) use
EMUBASE ?= $(TH)/emu/build/flash.k.call.bin
build/emu/flash.dsp.bin: dsp/hook/fv_hook.c dsp/hook/lnk_hook.cmd dsp/hook/build.sh src/*.h franken/*.h
	dsp/hook/build.sh
	@mkdir -p build/emu
	python3 tools/fvseg.py --flash $(EMUBASE) build/hook/fv_hook.out $@
build/emu/flash.dsprx.bin: build/emu/flash.dsp.bin
	python3 tools/fvseg.py --flash --rx-only $(EMUBASE) build/hook/fv_hook.out $@
build/st/YSF_air.pcm: $(B)/fv_host
	@mkdir -p build/st
	$(B)/fv_host selftest tests/data/speech_joe_radio.wav build/st > /dev/null
build/emu/wx_frames: tests/emu/wx_frames.c franken/dv_wiresx.h franken/dv_ysf.h
	@mkdir -p build/emu
	$(CC) -O2 -Ifranken $< -lm -o $@
build/emu/ysf_frames: tests/emu/ysf_frames.c franken/dv_ysf.h
	@mkdir -p build/emu
	$(CC) -O2 -Ifranken $< -lm -o $@
emu-dsp: build/emu/flash.dsp.bin build/emu/flash.dsprx.bin build/st/YSF_air.pcm build/emu/ysf_frames build/emu/wx_frames

# part B ARM patch on the emulator images: full (module + patch), receive-only module + patch, patch on the stock base
build/emu/flash.b.bin: build/emu/flash.dsp.bin arm/patch/* src/fv_pick.h src/fv_route.h src/fv_csb.h tools/armbuild.py tools/armhook.py tools/fvbadge.py tools/fvcs.py tests/data/cs_fixture.csv tests/data/nxdn_fixture.csv
	python3 tools/armbuild.py build/emu/flash.dsp.bin arm/patch/hooks.json build/arm/patch
	python3 tools/armpatch.py build/emu/flash.dsp.bin build/arm/patch/patch.json $@
build/emu/flash.brx.bin: build/emu/flash.dsprx.bin build/emu/flash.b.bin
	python3 tools/armpatch.py build/emu/flash.dsprx.bin build/arm/patch/patch.json $@
build/emu/flash.armonly.bin: build/emu/flash.b.bin
	python3 tools/armpatch.py $(EMUBASE) build/arm/patch/patch.json $@
# The firmware starts USB - and so the CAT COM port - only when the factory byte at settings offset 0x4FFF0 is 0;
# the emulator's image has 0xFF there (TH-D74 chapter 11). Every real radio ships it at 0, which is why the bench
# radio answers CAT and the emulator did not. settings_poke writes it the way the radio stores it, and only clears
# bits, so running it again on an image that already has 0 is harmless.
# The CW RECEIVER image: the FVCWRX=1 module (a different DSP build from the part-B one - only one of the two
# fits FVDDR at a time) plus the ARM patch, plus the CAT factory byte, because tests/emu/b_cwline.py reads
# FK L. Built from build/hook-cw, which tools/mkupdaters.sh --cwrx leaves behind.
build/emu/flash.cwrx.bin: build/hook-cw/fv_hook.out arm/patch/* src/fv_pick.h src/fv_csb.h tools/armbuild.py tools/fvcs.py tests/data/cs_fixture.csv tests/data/nxdn_fixture.csv
	@mkdir -p build/emu
	python3 tools/fvseg.py --flash $(EMUBASE) build/hook-cw/fv_hook.out build/emu/flash.cwrxdsp.bin
	python3 tools/armbuild.py build/emu/flash.cwrxdsp.bin arm/patch/hooks.json build/arm/patch
	python3 tools/armpatch.py build/emu/flash.cwrxdsp.bin build/arm/patch/patch.json build/emu/flash.cwrxraw.bin
	python3 $(TH)/emu/settings_poke.py build/emu/flash.cwrxraw.bin $@ 4FFF0 00

build/emu/flash.bcat.bin: build/emu/flash.b.bin
	python3 $(TH)/emu/settings_poke.py build/emu/flash.b.bin $@ 4FFF0 00

emu-flash: build/emu/flash.b.bin build/emu/flash.brx.bin build/emu/flash.armonly.bin build/emu/flash.bcat.bin

clean:
	rm -f $(B)/*.o $(B)/callok_test $(B)/fv_host $(B)/fv_ysfnet $(B)/fv_dvnet $(B)/mkperm $(B)/route_test $(B)/pick_test $(B)/txgate_test $(B)/pocsag_test $(B)/cid_test $(B)/cw_test $(B)/cwtone_test $(B)/cwfloor_test $(B)/cwfloor_test0 $(B)/cwtx_test $(B)/cwpub_test $(B)/cwarm_test $(B)/cwline_test $(B)/flag_test $(B)/cs_test $(B)/cs_test_real $(B)/fav_test $(B)/wiresx_test $(B)/wxeng_test $(B)/wxarm_test $(B)/trim_test $(B)/sdline_test $(B)/sdpost_test $(B)/txframes_test $(B)/txrel_test $(B)/e5_test
.PHONY: all test clean arm-patch web-payload cross-check emu-dsp emu-flash cs-real
