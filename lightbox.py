#! /usr/bin/python

import random
import time
import paho.mqtt.client as mqtt
import board
from digitalio import DigitalInOut, Direction

CHANNEL_ON  = False
CHANNEL_OFF = True

#defines all the channels pins
channels = {
				1: {"pin": board.D17, "channel": None},
				2: {"pin": board.D27, "channel": None},
				3: {"pin": board.D22, "channel": None},
				4: {"pin": board.D23, "channel": None},
				5: {"pin": board.D24, "channel": None},
				6: {"pin": board.D25, "channel": None},
				7: {"pin": board.D5, "channel": None},
				8: {"pin": board.D6, "channel": None}
		   }

# MQTT connection settings live in lightbox_config.py, which stays on the Pi
# and is not committed. See lightbox_config.example.py for the format.
from lightbox_config import mqtt_port, mqtt_broker, mqtt_client_id, mqtt_username, mqtt_password

mqtt_topic_command = "home/lighting/christmas_lights-command"
mqtt_topic_status = "home/lighting/christmas_lights-status"

#=================== HARDAWRE FUNCTIONS ===================	
def channel_setup():
	#setups up the channels for output and turns them off (True = Off)
	for channel in channels:
		channels[channel]["channel"] = DigitalInOut( channels[channel]["pin"] )
		channels[channel]["channel"].direction = Direction.OUTPUT
		channels[channel]["channel"].value = True
		
def channel_set( channel, state ):
	print( "Setting channel ", channel, " to ", state)
	channels[channel]["channel"].value = state
		
def allon():
	print( "Turning all channels on")
	for channel in channels:
		channels[channel]["channel"].value = CHANNEL_ON
		
def alloff():
	print( "Turning all channels off")
	for channel in channels:
		channels[channel]["channel"].value = CHANNEL_OFF

#=================== MQTT FUNCTIONS ===================
def mqtt_on_connect(client, userdata, flags, rc):
	print( "Connected with result code " + str(rc) )
	client.subscribe( mqtt_topic_command )

def mqtt_on_message(client, userdata, message):
	command = message.payload.decode()
	print( "Recieved command ", command )
	if command == 'ON': 
		allon()
		client.publish( mqtt_topic_status, "ON" )
	elif command == "OFF": 
		alloff()
		client.publish( mqtt_topic_status, "OFF" )
	else: 
		print("Unrecognized command")

channel_setup()

mqtt_client = mqtt.Client(mqtt_client_id, True)
mqtt_client.username_pw_set(mqtt_username, mqtt_password)
mqtt_client.on_connect = mqtt_on_connect
mqtt_client.on_message = mqtt_on_message

result_connect = mqtt_client.connect(mqtt_broker, mqtt_port)
time.sleep(5)

mqtt_client.loop_forever()