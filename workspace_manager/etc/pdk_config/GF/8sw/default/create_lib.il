;############################################################################
;##
;##   File Name:       create_lib.il
;##   Author:          hang.shi
;##   Time:            2026-05-12
;##   Version:         V1.0
;##   Description:     SKILL script to create library for GF 8sw process
;##
;##   NOTE (2026-05-15): techBindTechFile intentionally removed from this
;##   script. In IC231+SOS 7.20, calling techBindTechFile() inside an active
;##   SOS workarea triggers the ddsCheckinForm callback, which interrupts
;##   the -nograph -replay session immediately after the first library.
;##   Tech file binding is handled separately by techbind_lib.il (Phase 2),
;##   which runs after soscmd exitsos to avoid the callback conflict.
;##
;############################################################################

let((liblist libname lib)
    liblist = list()
    foreach( libname liblist
        unless(lib = ddGetObj(libname)
            lib = ddCreateLib(libname)
            printf("CREATE_LIB: %s created\n" libname)
        );unless
    );foreach
)
