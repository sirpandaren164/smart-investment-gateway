# เชื่อม GitHub Pages กับ Cloud Gateway

แพ็กนี้แยกจากเว็บไซต์ GitHub Pages. Deploy บนบริการที่รองรับ Python/Docker เช่น Render (ค่าใช้จ่ายและเงื่อนไขขึ้นกับผู้ให้บริการ). ตั้ง environment variables: APP_ACCESS_TOKEN แบบสุ่มอย่างน้อย 24 ตัวอักษร, PAGES_ORIGIN = https://ชื่อบัญชี.github.io (ไม่ใส่ชื่อ repository), SEC_USER_AGENT ตามข้อกำหนด SEC, ALPACA_KEY และ ALPACA_SECRET หากต้องการ Alpaca. ห้ามใส่ค่าจริงใน source code/repository.

เมื่อได้ URL HTTPS ของ Gateway ให้เข้าเว็บไซต์ Pages → ตั้งค่า → Cloud Gateway URL → APP_ACCESS_TOKEN → เชื่อม Cloud → สแกน. IEX ไม่ใช่ consolidated market; Yahoo เป็น historical preview; SIP ต้องมีสิทธิ์และข้อมูลสด. จำกัด 25 หุ้นต่อรอบ.

CORS อนุญาตเฉพาะ origin ที่ตั้งไว้; access token ยังจำเป็น. ข้อมูลพอร์ตไม่ถูกส่งไป gateway. ไม่เปิดบริการส่งคำสั่งจริง. ยังไม่ได้ทดสอบ API ตลาดจริงหรือ deploy จริง.
