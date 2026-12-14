#include <BLEDevice.h>
#include <BLEServer.h>
#include <BLEUtils.h>
#include <BLE2902.h>
#include "Wire.h"

const int MPU_ADDR = 0x68; // Default I2C address (0x69 if AD0 is pulled HIGH)

constexpr int BUTTON_PIN = 23;
constexpr char SERVICE_UUID[] = "df0a1236-f7ce-4f49-8ca1-3677b84b58c0";
constexpr char BUTTON_UUID[] = "563a715c-d3c5-4817-9e6d-ee6aec89e223";
constexpr char ANGLE_UUID[]   = "6f2b8c1e-3a47-4d9b-b5a1-0c8e7d4f2a91";

BLECharacteristic* buttonChar;
BLECharacteristic* angleChar;

class ServerCallbacks : public BLEServerCallbacks {
	void onConnect(BLEServer* server) override {
	}

	void onDisconnect(BLEServer *pServer) override{
		pServer->getAdvertising()->start();
	}
};

void setupBLE() {
	BLEDevice::init("Ship Remote");
	
	BLEServer* server = BLEDevice::createServer();
	server->setCallbacks(new ServerCallbacks());
	
	BLEService* service = server->createService(SERVICE_UUID);
	
  buttonChar = service->createCharacteristic(
		BUTTON_UUID,
		BLECharacteristic::PROPERTY_READ |
		BLECharacteristic::PROPERTY_NOTIFY );

	// Permet au client de se connecter aux notifications.
	buttonChar->addDescriptor(new BLE2902());
	buttonChar->setValue(0);

	angleChar = service->createCharacteristic(
		ANGLE_UUID,
		BLECharacteristic::PROPERTY_READ |
		BLECharacteristic::PROPERTY_NOTIFY );

	// Permet au client de se connecter aux notifications.
	angleChar->addDescriptor(new BLE2902());

	angleChar->setValue(0);

	service->start();
	
	BLEAdvertising* advertising = BLEDevice::getAdvertising();
	advertising->addServiceUUID(SERVICE_UUID);
	advertising->setScanResponse(true);
	advertising->start();
}

void setupMPU(){
  Wire.begin();
  
  // Wake up the MPU-6050 (it starts in sleep mode by default)
  Wire.beginTransmission(MPU_ADDR);
  Wire.write(0x6B); // PWR_MGMT_1 register
  Wire.write(0x00); // Set to 0 to wake up
  Wire.endTransmission(true);
}

void setup() {
	Serial.begin(115200);
	pinMode(BUTTON_PIN, INPUT_PULLUP);
  setupMPU();
	setupBLE();
}

void loop() {
  static unsigned long angleTimer = 0;
  if (millis() - angleTimer >= 100) {
    angleTimer = millis(); //reset timer
    // Point to the first accelerometer data register (ACCEL_XOUT_H)
    Wire.beginTransmission(MPU_ADDR);
    Wire.write(0x3B);
    Wire.endTransmission(false);
    
    // Request 6 bytes (2 bytes each for X, Y, and Z axes)
    Wire.requestFrom(MPU_ADDR, 6, true);
    
    // Combine high and low bytes into 16-bit signed integers
    int16_t rawAccX = Wire.read() << 8 | Wire.read();
    int16_t rawAccY = Wire.read() << 8 | Wire.read();
    int16_t rawAccZ = Wire.read() << 8 | Wire.read();
    
    // Convert raw values to g's (default sensitivity is ±2g -> 16384 LSB/g)
    float accX = rawAccX / 16384.0;
    float accY = rawAccY / 16384.0;
    float accZ = rawAccZ / 16384.0;
    
    // Calculate Roll angle in degrees
    float roll = atan2(accY, accZ) * 180.0 / PI;

    angleChar->setValue(roll);
    angleChar->notify();
  }
  
	
	// ---- Button: non-blocking debounce ----
  static bool lastStable = false;
  static bool lastRead = false;
  static unsigned long lastChange = 0;

  bool v = digitalRead(BUTTON_PIN);
  if (v != lastRead) {
    lastRead = v;
    lastChange = millis();
  }
  if ((millis() - lastChange) > 30 && v != lastStable) {
    lastStable = v;
    buttonChar->setValue((int)v);
    buttonChar->notify();
  }
}
