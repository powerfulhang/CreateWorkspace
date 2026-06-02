############################################################################
##
##   File Name:       module_temp_other.sh05.cshrc
##   Author:          hang.shi
##   Time:            2026-05-29
##   Version:         V1.1
##   Description:     sh05 test-env override for other/generic EDA modules
##                    Hand-mapped from production module_temp_other.cshrc via
##                    'module av' snapshot in log/round26_sh05_module_av.txt
##
##   Missing from sh05 (no equivalent in 'module av' 2026-05-28):
##     - assura/04.16_618_113  (no assura module)
##     - ius/incisive15.20     (no ius/incisive module)
##     - ads/2020              (no ads module)
##     - cadscript/4.7.5       (no cadscript module)
##
##   Note: source terminal template first so 'module' is defined even when
##         this file is sourced from a non-login csh/tcsh shell.
##
############################################################################

if ( -e /CAD_Tools/system/bin/terminal/template.cshrc ) then
    source /CAD_Tools/system/bin/terminal/template.cshrc
endif

module purge

# load license
module load lic/lic

# load smartermicro env (sh05: OneShot replaces smartermicro/2022)
module load OneShot/2026

# load cadence IC (sh05: ic/231.030 replaces ic/06.18.250)
module load ic/231.030

# load cadence spectre (sh05: spectre/201 replaces spectre/18.10.077)
module load spectre/201

# TODO(sh05): assura/04.16_618_113 — no equivalent in 'module av' snapshot 2026-05-28

# TODO(sh05): ius/incisive15.20 — no equivalent in 'module av' snapshot 2026-05-28

# load synopsys

# load mentor calibre (sh05: calibre/2022 replaces calibre/2021.4_33.16)
module load calibre/2022

# TODO(sh05): ads/2020 — no equivalent in 'module av' snapshot 2026-05-28

# load sos (sh05: sos/705 replaces sos/7.05)
module load sos/705

# TODO(sh05): cadscript/4.7.5 — no equivalent in 'module av' snapshot 2026-05-28

# load eda_alias (sh05: eda/eda_alias replaces eda_alias/eda_alias2)
module load eda/eda_alias

# pdk info
