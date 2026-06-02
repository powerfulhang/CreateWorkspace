############################################################################
##
##   File Name:       module_temp_other.cshrc
##   Author:          hang.shi
##   Time:            2026-05-28
##   Version:         V1.1
##   Description:     EDA module config template for other/generic processes (is-avail guarded)
##
############################################################################

module purge

# load license
module is-avail lic/lic && module load lic/lic

# load default
module is-avail smartermicro/2022 && module load smartermicro/2022

# load cadence
module is-avail ic/06.18.250 && module load ic/06.18.250
module is-avail spectre/18.10.077 && module load spectre/18.10.077
module is-avail assura/04.16_618_113 && module load assura/04.16_618_113
module is-avail ius/incisive15.20 && module load ius/incisive15.20

# load synopsys

# load mentor
module is-avail calibre/2021.4_33.16 && module load calibre/2021.4_33.16

# load keysight
module is-avail ads/2020 && module load ads/2020

# load sos
module is-avail sos/7.05 && module load sos/7.05

# load cus
module is-avail cadscript/4.7.5 && module load cadscript/4.7.5

# pdk info
