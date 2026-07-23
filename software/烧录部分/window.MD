mpremote connect list
mpremote connect COM4 repl # 进入python

mpremote connect COM4 fs cp main.py :
其中
:
表示 ESP32 根目录。

mpremote connect COM4 fs cp -r lib :

mpremote connect COM4 run test.py # 直接执行

# 1. 复制 lib 目录到设备
mpremote connect COM4 fs cp -r lib :

# 2. 复制主程序
mpremote connect COM4 fs cp main.py :

# 3. 复制配置
mpremote connect COM4 fs cp config.py :

# 4. 验证文件是否到位
mpremote connect COM4 fs ls
mpremote connect COM4 fs ls lib/