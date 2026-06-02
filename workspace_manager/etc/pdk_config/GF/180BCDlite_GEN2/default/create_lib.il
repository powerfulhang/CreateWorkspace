;############################################################################
;##
;##   File Name:       create_lib.il
;##   Author:          hang.shi
;##   Time:            2026-05-12
;##   Version:         V1.0
;##   Description:     SKILL script to create library for GF 180BCDlite_GEN2 process
;##
;############################################################################

;##   NOTE (2026-05-15): techBindTechFile intentionally removed.
;##   See config/pdk_config/GF/8sw/default/create_lib.il for full rationale.
;##   Tech file binding is performed by techbind_lib.il (Phase 2).

let((liblist libname lib)
    liblist = list()
    foreach( libname liblist
        println(libname)
        unless(lib = ddGetObj(libname)
            lib = ddCreateLib(libname)
            printf("CREATE_LIB: %s created\n" libname)
        );unless
    );foreach
)
