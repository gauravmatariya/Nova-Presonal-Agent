const { execSync } = require('child_process');
const target = execSync(`powershell -NoProfile -Command "$w = New-Object -ComObject WScript.Shell; $s = $w.CreateShortcut('C:\\Users\\gaura\\Desktop\\Nova.lnk'); Write-Host Target: $s.TargetPath; Write-Host WorkingDir: $s.WorkingDirectory; Write-Host Arguments: $s.Arguments"`).toString();
console.log(target);
