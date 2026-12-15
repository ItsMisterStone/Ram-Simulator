# Run from the hdl folder:  cd <path>/ram_simulator/hdl   then   do run.do
if {![file exists work]} {vlib work}
vlog alloc_ctrl.v alloc_ctrl_tb.v
vsim -voptargs=+acc work.alloc_ctrl_tb

add wave -divider Inputs
add wave sim:/alloc_ctrl_tb/clk
add wave sim:/alloc_ctrl_tb/rst
add wave sim:/alloc_ctrl_tb/start
add wave sim:/alloc_ctrl_tb/op
add wave -radix unsigned sim:/alloc_ctrl_tb/pid_in
add wave -radix unsigned sim:/alloc_ctrl_tb/size_in
add wave -divider Outputs
add wave sim:/alloc_ctrl_tb/done
add wave sim:/alloc_ctrl_tb/success
add wave -radix unsigned sim:/alloc_ctrl_tb/addr
add wave sim:/alloc_ctrl_tb/overflow
add wave -divider FSM
add wave -radix unsigned sim:/alloc_ctrl_tb/dut/state

run -all
wave zoom full