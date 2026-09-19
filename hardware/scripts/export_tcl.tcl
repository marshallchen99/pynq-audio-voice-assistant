# 从现有 Vivado 项目导出 BD TCL (PYNQ 2.x 需要)

set script_dir   [file dirname [file normalize [info script]]]
set project_root [file normalize [file join $script_dir ".."]]
set build_dir    [file normalize [file join $project_root "build"]]
set project_file [file join $build_dir "vivado_dma" "audio_dma.xpr"]

if {![file exists $project_file]} {
    error "Project not found: $project_file"
}

open_project $project_file

set bd_name "audio_dma_system"
set bd_file [get_files -of_objects [get_filesets sources_1] "${bd_name}.bd"]

if {$bd_file eq ""} {
    error "Block design not found: ${bd_name}.bd"
}

open_bd_design $bd_file

set overlay_dir [file join $project_root "overlay"]
file mkdir $overlay_dir
set tcl_file [file join $overlay_dir "audio_dma.tcl"]

write_bd_tcl -force $tcl_file

puts "================================================================"
puts "TCL exported:"
puts "  $tcl_file"
puts "================================================================"

close_project
