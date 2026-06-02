############################################################################
##
##   File Name:       alias_gen.csh
##   Author:          hang.shi
##   Time:            2026-05-28
##   Version:         V1.0
##   Description:     Dynamic WaferID alias generator (Round 28+ — wm managed)
##
##   Sources: /etc/csh.cshrc → this file → aliases built from /project/Design_Data/
##   Round 27: eda_alias/eda_alias2 replaced by eda/eda_alias
##   Round 28: cad.admin hardcode replaced by ${user} variable
##
##   On sh05: /CAD_Tools/system/alias_gen.csh is a symlink to this file.
##
############################################################################
if ( -d /project/Design_Data ) then
    foreach wdir (/project/Design_Data/*)
        if ( -f "${wdir}/config/eda_config/module_temp.cshrc" ) then
            set wid = ${wdir:t}
            set cds_user = ${wdir}/work_libs/${user}/workspace/CDS_workspace
            if ( -f "${cds_user}/csh_init" ) then
                alias ${wid} "source ${wdir}/config/eda_config/module_temp.cshrc; cd ${wdir}/work_libs/\$user/workspace/CDS_workspace && source ${wdir}/work_libs/\$user/workspace/CDS_workspace/csh_init && module load eda/eda_alias"
            else
                alias ${wid} "source ${wdir}/config/eda_config/module_temp.cshrc; cd ${wdir}/work_libs/\$user/workspace/CDS_workspace && module load eda/eda_alias"
            endif
        endif
    end
    unset wdir wid cds_user
endif
