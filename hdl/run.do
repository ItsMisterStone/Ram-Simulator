# Run from the hdl folder:  cd <path>/ram_simulator/hdl   then   do run.do
if {![file exists work]} {vlib work}
vlog alloc_ctrl.v alloc_ctrl_tb.v
vsim -voptargs=+acc work.tb_alloc_ctrl

add wave -divider Inputs
add wave sim:/tb_alloc_ctrl/clk
add wave sim:/tb_alloc_ctrl/rst
add wave sim:/tb_alloc_ctrl/start
add wave sim:/tb_alloc_ctrl/op
add wave -radix unsigned sim:/tb_alloc_ctrl/pid_in
add wave -radix unsigned sim:/tb_alloc_ctrl/size_in
add wave -divider Outputs
add wave sim:/tb_alloc_ctrl/done
add wave sim:/tb_alloc_ctrl/success
add wave -radix unsigned sim:/tb_alloc_ctrl/addr
add wave sim:/tb_alloc_ctrl/overflow
add wave -divider FSM
add wave -radix unsigned sim:/tb_alloc_ctrl/dut/state

run -all
wave zoom full