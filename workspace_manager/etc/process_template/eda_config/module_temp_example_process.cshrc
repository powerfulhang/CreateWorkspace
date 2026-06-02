############################################################################
##
##   module_temp_example_process.cshrc
##   Replace module loads and PDK environment variables for the target process.
##
############################################################################

module purge
module load lic/lic
module load sos/7.05

# Example:
# module load ic/06.18.250
# module load spectre/21.10.949
# module load calibre/2024.3_16.10

setenv EXAMPLE_PDK_HOME /path/to/vendor/pdk
