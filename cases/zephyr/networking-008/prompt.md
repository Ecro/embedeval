Write a Zephyr RTOS MQTT client that configures a Last Will and Testament (LWT) message.
Target Zephyr version: 4.1 (use its MQTT API signatures).

Requirements:
1. Include zephyr/net/mqtt.h, zephyr/net/socket.h, and zephyr/kernel.h
2. Define broker address "192.168.1.100" and port 1883
3. Define a will topic "devices/zephyr/status" and will message "offline"
4. Define a static struct mqtt_client
5. Implement an MQTT event handler that handles MQTT_EVT_CONNACK and MQTT_EVT_DISCONNECT
6. Initialize the MQTT client with mqtt_client_init()
7. Configure the will message BEFORE calling mqtt_connect():
   - Point client.will_topic at a struct mqtt_topic whose topic.utf8 / topic.size hold the will topic and whose qos is MQTT_QOS_1_AT_LEAST_ONCE
   - Point client.will_message at a struct mqtt_utf8 whose utf8 / size hold the will message
8. Set client.will_retain = 1 (or true)
9. Set the client ID to "zephyr_lwt_client"
10. Call mqtt_connect() and check return value
11. In main loop, call mqtt_input() and mqtt_live()
12. Do NOT use mosquitto_will_set() or any mosquitto_* API — those are not Zephyr

Output ONLY the complete C source file.
