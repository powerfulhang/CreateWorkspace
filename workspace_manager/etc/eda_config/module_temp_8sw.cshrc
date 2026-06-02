############################################################################
##
##   File Name:       module_temp_8sw.cshrc
##   Author:          hang.shi
##   Time:            2026-05-28
##   Version:         V1.1
##   Description:     EDA module config template for 8sw process (is-avail guarded)
##
############################################################################

module purge

# load license
module is-avail lic/lic && module load lic/lic

# load default
module is-avail smartermicro/2022 && module load smartermicro/2022

# load cadence
module is-avail ic/06.18.250 && module load ic/06.18.250
#7.0 module load ic/06.18.250
#8.0 module load ic/23.10.120
module is-avail spectre/21.10.949 && module load spectre/21.10.949
module is-avail assura/04.16.618_113 && module load assura/04.16.618_113
module is-avail xcelium/22.09.001 && module load xcelium/22.09.001

# load synopsys1

# load mentor
module is-avail calibre/2024.3_16.10 && module load calibre/2024.3_16.10
# module load calibre/2024.2_36.24
#8.0 module load calibre/2024.2_36.24
#7.0 module load calibre/2022.4_28.13

# load keysight
module is-avail ads/2021 && module load ads/2021
#7.0 module load ads/2021
#8.0 module load ads/2024

# load sos
module is-avail sos/7.05 && module load sos/7.05

# load cus
module is-avail cadscript/4.7.5 && module load cadscript/4.7.5
# pdk info
