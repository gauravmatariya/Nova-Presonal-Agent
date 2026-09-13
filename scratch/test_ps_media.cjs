const { spawn } = require('child_process');
const path = require('path');

const sampleMp3 = path.resolve(__dirname, '../backend/tts_test_outputs/phrase_3_agent.mp3');
console.log('Testing file:', sampleMp3);
const t0 = Date.now();

const psPlayScript = `
  Add-Type -AssemblyName presentationCore;
  $player = New-Object System.Windows.Media.MediaPlayer;
  $player.Open([System.Uri]'${sampleMp3.replace(/'/g, "''")}');
  $player.Play();
  $timeout = 0;
  while (!$player.NaturalDuration.HasTimeSpan -and $timeout -lt 60) {
    Start-Sleep -Milliseconds 50;
    $timeout++;
  }
  if ($player.NaturalDuration.HasTimeSpan) {
    $dur = $player.NaturalDuration.TimeSpan.TotalSeconds;
    Write-Host "Real duration detected: $dur (wait loops: $timeout)"
    Start-Sleep -Milliseconds ([int]($dur * 1000 + 200));
  } else {
    Write-Host "Fallback sleep 4s"
    Start-Sleep -Seconds 4;
  }
  $player.Close();
`;

const child = spawn('powershell.exe', ['-NoProfile', '-Command', psPlayScript]);
child.stdout.on('data', d => console.log(d.toString()));
child.stderr.on('data', d => console.error(d.toString()));
child.on('close', code => console.log('Exited code:', code, 'Total elapsed ms:', Date.now() - t0));
