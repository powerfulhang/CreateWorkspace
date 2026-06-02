;############################################################################
;##
;##   File Name:       techbind_lib.il
;##   Author:          hang.shi
;##   Time:            2026-05-15
;##   Version:         V1.0
;##   Description:     Phase 2 SKILL script - tech file binding only (GF 180BCDlite_GEN2)
;##
;##   PURPOSE / BACKGROUND: see GF/8sw/default/techbind_lib.il for full notes.
;##   Must be run after soscmd exitsos -F.
;##
;############################################################################

let((liblist libname lib)
    liblist = list()
    foreach( libname liblist
        lib = ddGetObj(libname)
        if(lib then
            techBindTechFile(lib "cmos180bcdlG2")
            printf("TECHBIND: %s -> cmos180bcdlG2\n" libname)
        else
            printf("TECHBIND WARNING: library %s not found via ddGetObj, skipping\n" libname)
        );if
    );foreach
)
