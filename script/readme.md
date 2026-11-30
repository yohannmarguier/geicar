How to monitor power consumption : 

You need the plug the correct ESP using USB port, otherwise an error log will appear

First steps are similar for both interface and csv only script
---
1. Connect to the raspbery:

ssh pi@10.105.1.166

On the raspbery:
pi@geicar:~$ source install/setup.sh 
pi@geicar:~$ ros2 launch geicar_start geicar.launch.py

You can also launch only the power monitor using :
pi@geicar:~$ ros2 run power_monitor power_publisher

---

2. Listen to a topic: (OPTIONAL)
there are 8 topics created through power_monitor:
/arduino/i1 [std_msgs/msg/Float32] -> Direct input of the esp
/arduino/i2 [std_msgs/msg/Float32]
/arduino/i3 [std_msgs/msg/Float32]
/arduino/i4 [std_msgs/msg/Float32]

/power_Jetson [std_msgs/msg/Float32] -> compute the power for the jetson (i1 * 12V)
/power_Raspberry [std_msgs/msg/Float32]
/power_ST1 [std_msgs/msg/Float32]
/power_ST2 [std_msgs/msg/Float32]

to listen to one topic :
pi@geicar:~$ ros2 topic echo /power_Jetson
---
3. monitor the enrgy:
go in : /home/pi/script

launch either GUI_live_power_plot.py or power_trace_csv.py

3.i. GUI_live_plot.py
this script create a csv to save the consumption and create a live interface of the consumption
/!\ YOU MUST USE THE -X OPTION TO STREAM THE INTERFACE WHEN CONNECTING USING SSH (ssh -X pi@10.105.1.166)
pi@geicar:~/script$ python3 GUI_live_plot.py

3.ii. power_trace_csv.py 
pi@geicar:~/script$ python3 power_trace_csv.py
Only create the csv file

---
4. Retreive the csv file
on the pc you want to retreive the file:

^^chauv@insa-14456:~/Bureau/5A/geicar/result$ scp pi@10.105.1.166:/home/pi/script/power_log_20261128_102930.csv .

You can then analyse the csv.