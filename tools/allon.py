import time
import board
from digitalio import DigitalInOut, Direction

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
	
#setups up the channels for output and turns them off
for channel in channels:
	channels[channel]["channel"] = DigitalInOut( channels[channel]["pin"] )
	channels[channel]["channel"].direction = Direction.OUTPUT
	channels[channel]["channel"].value = True
	
	
#turns all channels on
for channel in channels:
	channels[channel]["channel"].value = False