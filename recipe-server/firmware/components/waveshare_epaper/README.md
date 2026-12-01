ESPHome 2026.8.2 waveshare_epaper (GPLv3, https://github.com/esphome/esphome), copied
for the friend panel only. One change: FAST_TEMP_C at the top of waveshare_epaper.cpp
(the stock driver sends 0x5A = 90 C, and +20 for partial updates).
