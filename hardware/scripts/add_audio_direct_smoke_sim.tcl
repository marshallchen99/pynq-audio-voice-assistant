# Add the lightweight AudioDirect direct-path simulation to the current project.
#
# Usage inside Vivado Tcl Console:
#   source <repo>/hardware/scripts/add_audio_direct_smoke_sim.tcl
#   launch_simulation

set script_dir [file dirname [file normalize [info script]]]
set project_root [file normalize [file join $script_dir ".."]]
set ip_src [file join $project_root "ip_repo" "audio_direct_1.1" "src"]
set sim_src [file join $project_root "sim" "tb_audio_direct_path_smoke.sv"]

if {[llength [get_projects -quiet]] == 0} {
  error "Open the audio_direct_overlay Vivado project before sourcing this script."
}

set_property target_language Verilog [current_project]
set_property simulator_language Mixed [current_project]

add_files -fileset sim_1 -norecurse $sim_src
add_files -fileset sim_1 -norecurse [file join $ip_src "audio_direct_path.v"]
add_files -fileset sim_1 -norecurse [file join $ip_src "PdmDes.v"]
add_files -fileset sim_1 -norecurse [file join $ip_src "PdmSer.v"]

set_property top tb_audio_direct_path_smoke [get_filesets sim_1]
update_compile_order -fileset sim_1

puts "AudioDirect smoke simulation ready."
puts "Top: tb_audio_direct_path_smoke"
puts "Run: launch_simulation"
