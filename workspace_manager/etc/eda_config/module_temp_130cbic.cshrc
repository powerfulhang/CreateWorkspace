############################################################################
##
##   File Name:       module_temp_130cbic.cshrc
##   Author:          hang.shi
##   Time:            2026-05-11
##   Version:         V1.0
##   Description:     EDA module config template for 130cbic process
##
############################################################################

module purge

# load license
# module load lic/lic
module load lic/lic

# load default
module load smartermicro/2022

# load cadence
#7.0 module load ic/06.18.250
#8.0 module load ic/23.10.120
module load ic/23.10.120
# module load spectre/21.10.949
module load spectre/23.10.063
# module load assura/04.16.618_113
module load assura/04.17_231_001
# module load ius/incisive15.20
module load xcelium/22.09.001

# load synopsys

# load mentor
module load calibre/2025.2_45.25
# module load calibre/2025.2_38.18
# module load calibre/2024.4_39.16
# module load calibre/2024.3_16.10
#8.0 module load calibre/2024.2_36.24
#7.0 module load calibre/2022.4_28.13

# load keysight
#7.0 module load ads/2021
module load ads/2024

# load sos
module load sos/7.05

# load cus
module load cadscript/4.7.5

# pdk info
setenv GF_PDK_HOME /pdk/GF_PDK/130CBIC/V1.0_2.0
