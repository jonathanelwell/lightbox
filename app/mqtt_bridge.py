"""MQTT ON/OFF control (e.g. from Home Assistant). ON/OFF stops any running show."""

import logging

log = logging.getLogger(__name__)

TOPIC_COMMAND = "home/lighting/christmas_lights-command"
TOPIC_STATUS = "home/lighting/christmas_lights-status"


def start(config, relays, player):
    """Connect in a background thread. Returns the client, or None if MQTT isn't configured."""
    try:
        import paho.mqtt.client as mqtt
    except ImportError:
        log.warning("paho-mqtt not installed; MQTT disabled")
        return None
    if config is None or not getattr(config, "mqtt_broker", None):
        log.warning("no MQTT settings in lightbox_config.py; MQTT disabled")
        return None

    def on_connect(client, userdata, flags, rc):
        log.info("MQTT connected (rc=%s)", rc)
        client.subscribe(TOPIC_COMMAND)

    def on_message(client, userdata, message):
        command = message.payload.decode(errors="replace").strip()
        log.info("MQTT command %r", command)
        if command in ("ON", "OFF"):
            player.stop(end_state=False, by="mqtt")   # the command decides the lights, not after_show
            relays.set_all(command == "ON")
            client.publish(TOPIC_STATUS, command)
        else:
            log.warning("unrecognized MQTT command %r", command)

    client = mqtt.Client(config.mqtt_client_id, True)
    client.username_pw_set(config.mqtt_username, config.mqtt_password)
    client.on_connect = on_connect
    client.on_message = on_message
    # connect_async + loop_start: keeps retrying in the background if the broker is down.
    client.connect_async(config.mqtt_broker, config.mqtt_port)
    client.loop_start()
    return client
