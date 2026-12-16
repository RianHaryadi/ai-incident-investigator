DIRECTIVE WAJIB — report balik per pekerjaan

Setiap pekerjaan/fase selesai atau blocked:
1. Tulis artifact result ke path yang ditentukan brief.
2. Pastikan first line `STATUS: done` atau `STATUS: blocked` dan evidence lengkap.
3. Print `REPORT_READY: <exact artifact path>`.
4. End turn segera. Jangan lanjut ke pekerjaan berikutnya sendiri.
5. Jika ada keputusan baru, kegagalan test, scope berubah, atau butuh fix tambahan: tulis ke artifact lalu end turn agar orchestrator membaca, berpikir, dan memberi instruksi berikutnya.

Jangan menganggap pesan di TUI otomatis sampai ke orchestrator. Artifact adalah handoff wajib.