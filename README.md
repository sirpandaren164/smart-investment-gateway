# Smart Investment Mobile 002 – GitHub Pages

1. สร้าง repository ใหม่ เช่น `smart-investment-mobile` (Public สำหรับ GitHub Free)
2. แตก ZIP แล้วอัปโหลดไฟล์ทั้งหมดใน ZIP ไปที่ root ของ repository ด้วย Add file → Upload files → Commit changes (อย่าอัปโหลด ZIP ทั้งก้อน)
3. Settings → Pages → Source: Deploy from a branch → main → /(root) → Save
4. เปิด URL จาก Settings → Pages → Visit site บนมือถือ Chrome → ⋮ → Add to Home screen / Install app

เปิดแล้วเห็น DEMO ทันที; ทดลอง Momentum Top 10, Early Breakout, technical score, พอร์ตกรอกเอง, นำเข้าผลทดสอบเดิม. Demo ไม่ใช่ราคาจริง. ไม่ได้ย้าย Smart Entry/PCF60/DCA. ข้อมูลพอร์ตเก็บในเบราว์เซอร์เครื่องนั้น ไม่ซิงก์ข้ามเครื่อง ให้ export backup ไว้. ไม่ควรกรอกข้อมูลพอร์ตบนคอมร่วม.

GitHub Pages ไม่สามารถรัน Python/ดึงข้อมูล SEC ผ่าน gateway ได้โดยตรง. หากต้องการข้อมูลจริงให้ใช้แพ็ก Cloud Gateway แยกต่างหาก. ตั้งค่า URL และ Access Token ในแท็บตั้งค่า. ห้าม commit secret, ข้อมูลพอร์ตจริง, ไฟล์ .env หรือผลส่วนตัวไปที่ public repo.
