# Copy to lightbox_config.py on the Pi (/srv/lightbox/) and fill in real values.
# lightbox_config.py is git-ignored and is never overwritten by deploy.ps1.
# Every setting is optional; without MQTT settings the MQTT bridge is disabled.

mqtt_port = 1883
mqtt_broker = 'your-broker.example.com'
mqtt_client_id = 'xmas_lightbox'
mqtt_username = 'your-username'
mqtt_password = 'your-password'

# Web UI port (default 8080; port 80 is taken by Apache on the Pi).
# web_port = 8080

# Show button input (board pin name). Default 'D26' = BCM 26 = physical pin 37.
# Active-low with a pull-up. None disables the button.
# button_pin = 'D26'

# Where songs, sequences and settings are stored.
# data_dir = '/srv/lightbox/data'

# mpv audio output, e.g. 'alsa/plughw:CARD=Headphones'. List options with:
#   mpv --audio-device=help
# None uses the system default.
# audio_device = None


# ALSA mixer used by the volume slider. List controls with: amixer -c Headphones scontrols
# mixer_card = 'Headphones'
# mixer_control = 'Headphone'
