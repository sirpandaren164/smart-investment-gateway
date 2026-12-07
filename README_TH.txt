SMART INVESTMENT MOBILE — Build M001 / 006.20 research core

A. ทดลองแบบไม่ลง Python
เปิดไฟล์ Smart_Investment_Mobile_001.html ด้วย Chrome/Edge หรือเบราว์เซอร์ที่รองรับไฟล์ HTML ในเครื่อง
(มือถือบางรุ่นหรือเครื่องที่ถูกจำกัดสิทธิ์อาจเปิดไฟล์ HTML ไม่ได้ ให้ใช้วิธี B เมื่อเผยแพร่แล้ว)
เลือก DEMO แล้วกดสแกน ข้อมูล TEST01–TEST13 เป็นข้อมูลสมมติเท่านั้น
ทดลองบันทึกพอร์ตเอง นำเข้าผลสแกน JSON/JSONL และ economic_summary.json ได้
พอร์ตเก็บใน localStorage ของเบราว์เซอร์ ไม่ส่งขึ้น Cloud; สำรอง JSON เป็นระยะ

B. ใช้ราคาตลาดจริงบน Cloud (ยังไม่ได้ Deploy)
ไม่ต้องลง Python ในมือถือ/PC แต่ Cloud จะรัน Python core ภายใน Docker
1. แตก ZIP บนเครื่องที่อนุญาต นำไฟล์ทั้งหมดในโฟลเดอร์ mobile_build001 ขึ้น GitHub private repository ผ่านเบราว์เซอร์
2. เปิด https://dashboard.render.com/ สร้าง Web Service จาก repository ที่เชื่อมไว้ เลือก Docker runtime
   Dockerfile และ render.yaml มีให้ในแพ็ก สามารถเลือก Blueprint แทนได้
   ตรวจสอบค่าใช้จ่ายและข้อจำกัดของแผนที่เลือกก่อน Deploy; แผนฟรีอาจพักการทำงาน
3. ตั้ง Environment ของ service:
   APP_ACCESS_TOKEN = รหัสสุ่มที่คาดเดายาก อย่างน้อย 24 ตัวอักษร (จำไว้สำหรับเปิด app)
   ALPACA_KEY / ALPACA_SECRET = credentials สำหรับ market data (ไม่ต้องใส่ถ้าใช้ Yahoo อย่างเดียว)
   SEC_USER_AGENT = ชื่อองค์กรหรือชื่อผู้ใช้และอีเมลติดต่อจริง เช่น Organization research@example.com (เปลี่ยนเป็นของจริง)
   ห้ามใส่ secret ใน GitHub, ไฟล์ HTML หรือส่งในแชต
4. เปิด HTTPS URL ที่ Render ให้มา กรอก APP_ACCESS_TOKEN ที่เมนูตั้งค่า แล้วเลือก feed
   Yahoo: ย้อนหลังอย่างน้อย 20 นาทีโดยเจตนา; ไม่ใช่สัญญาณสด; ใช้ได้สูงสุด 25 หุ้น
   Alpaca IEX: ข้อมูลบางตลาดเท่านั้น ใช้ WATCH เท่านั้น; อาจไม่ผ่านเกณฑ์ coverage 90%
   Alpaca SIP: ต้องได้รับสิทธิ์ SIP ราคาสด; สแกน RTH เมื่อมี 31 นาทีแรกครบ; หากข้อมูลเก่าเกิน 120 วินาที/coverage ต่ำจะไม่แสดงอันดับ
   SEC/News: แตะหุ้นที่ได้จาก Cloud แล้วกดตรวจงบ; SEC ต้องมีข้อมูลครบและ sector ที่รองรับ; news ต้องมีสิทธิ์ Alpaca
5. Android Chrome → ⋮ → Install app / Add to Home screen; iPhone Safari → Share → Add to Home Screen
   การติดตั้ง PWA ต้องเปิดจาก HTTPS URL ที่ Deploy แล้ว ไม่ใช่ไฟล์ HTML ที่เปิดออฟไลน์

C. ข้อจำกัดและความปลอดภัย
- รุ่นแรก mobile ไม่ใช่ APK และไม่ได้ย้าย UI Smart Entry, PCF60, DCA, Paper 4 โมเดล หรือ full 12-month backtest เข้ามา
- เครื่องยนต์ M16/M17/M18/M19/M20 ต้นฉบับถูกคัดลอกใน core; ไม่มีการแก้กติกาหรือไฟล์บัญชีบนเครื่องเดิม
- Cloud scan ใช้ M16/M20 สูตรเดิม, M18 annual score, market context; รุ่นนี้เลือก watchlist ได้ 1–25 หุ้น ไม่ใช่ S&P 500 ทั้งหมด
- ผล scan import และ IEX/Yahoo เป็น watch/research ไม่ส่งคำสั่งซื้อขาย มี API token gate; ไม่ใช่ security audit
- ไม่มี auto-run 24/7, push notification, cloud portfolio sync หรือ broker execution; ข้อมูลราคาสดและ SEC ยังไม่ผ่านการทดสอบ API จริง
- Economic Lab อ่านผล JSON เท่านั้น; backtest engine เดิมอยู่ใน core สำหรับงานต่อไป
- ยังไม่ Deploy จริง ไม่ได้ทดสอบบน Android/iPhone จริง; ใช้ Chromium mobile viewport ใน sandbox แสดง UI แบบ in-memory
- localStorage ข้ามการเปิดหน้าและ PWA service-worker installation ยังไม่ยืนยัน เพราะ browser test จำกัด navigation
- อย่าใช้โปรแกรมเพื่อหลีกเลี่ยงนโยบาย IT โรงพยาบาล ใช้บนอุปกรณ์/เครือข่ายที่ได้รับอนุญาต และไม่บันทึกข้อมูลผู้ป่วยหรือข้อมูลโรงพยาบาลลงในแอปนี้

เอกสาร: https://render.com/docs/web-services
https://developer.mozilla.org/en-US/docs/Web/Progressive_web_apps/Guides/Making_PWAs_installable
