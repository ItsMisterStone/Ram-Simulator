# In ModelSim first:  cd <path>/ram_simulator/hdl     then:  do run_vectors.do
if {![file exists work]} {vlib work}
vlog alloc_ctrl.v vectors_tb.v
vsim work.vectors_tb
run -all