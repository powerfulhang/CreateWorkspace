;############################################################################
;##
;##   File Name:       techbind_lib.il
;##   Author:          hang.shi
;##   Time:            2026-05-15
;##   Version:         V1.0
;##   Description:     Phase 2 SKILL script - tech file binding only (GF 8sw)
;##
;##   PURPOSE:
;##   This script is the Phase 2 counterpart to create_lib.il.
;##   It only calls techBindTechFile() on already-created libraries.
;##   It must be run AFTER soscmd exitsos -F so that the SOS workarea
;##   is no longer active and the ddsCheckinForm callback is not triggered.
;##
;##   BACKGROUND:
;##   In IC231+SOS 7.20, techBindTechFile() inside an active SOS workarea
;##   triggers the ddsCheckinForm callback, which kills the -nograph -replay
;##   session after the first library. Separating techbind into its own
;##   Phase 2 replay (post-exitsos) avoids this conflict entirely.
;##
;############################################################################

let((liblist libname lib)
    liblist = list()
    foreach( libname liblist
        lib = ddGetObj(libname)
        if(lib then
            techBindTechFile(lib "csoi8sw")
            printf("TECHBIND: %s -> csoi8sw\n" libname)
        else
            printf("TECHBIND WARNING: library %s not found via ddGetObj, skipping\n" libname)
        );if
    );foreach
)
