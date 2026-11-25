import time
import board
import random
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

for cycles in range(1, 5):
	channels_untriggered = [1,2,3,4,5,6,7,8]
	#randomly turns channels on
	for on_index in range(0, 8):
		channel = random.choice( channels_untriggered )
		print( "Turning ON channel ", channel )
		channels[channel]["channel"].value = False
		remove_index = channels_untriggered.index( channel )
		channels_untriggered.pop( remove_index )
		time.sleep(.1)
	channels_untriggered = [1,2,3,4,5,6,7,8]
	#randomly turns channels off
	for o in range(0, 8):
		channel = random.choice( channels_untriggered )
		print( "Turning OFF channel ", channel )
		channels[channel]["channel"].value = True
		remove_index = channels_untriggered.index( channel )
		channels_untriggered.pop( remove_index )
		time.sleep(.1)
		
#time.sleep(1)