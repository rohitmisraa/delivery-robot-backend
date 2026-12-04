#pragma once
/* Copy to secrets.h (gitignored) and fill in. Values here override config.h. */
#define ROBOT_WIFI_SSID "your-wifi-name"
#define ROBOT_WIFI_PASSWORD "your-wifi-password"
/* VPS: https://delivery-robot.kryolabs.co   LAN test: http://<pc-ip>:8000 */
#define ROBOT_SERVER_BASE "https://delivery-robot.kryolabs.co"
/* Device token for role "motor": flask --app server.wsgi:app create-device --name motor --role motor */
#define ROBOT_DEVICE_TOKEN "paste-motor-token-here"
/* Optional: require a password for wireless (OTA) uploads. */
#define ROBOT_OTA_PASSWORD ""
