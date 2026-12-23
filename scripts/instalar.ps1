# Instala ou atualiza o Robô SRP para o usuário atual (sem administrador) e cria os atalhos.
# Vai dentro do zip do release; rode pelo instalar.cmd (duplo clique) na pasta extraída.
# Preserva o que já existe no destino: config.json, aprendizado.json, progresso.json, logs\ e planilhas\
# (inclusive a BASE PADRAO: o modelo do zip só é copiado se ela não existir).
# A autoatualização do app chama este script com -SemAtalhos -Esperar 60 -Abrir -Log <arquivo>.
param(
    [string]$Destino = "$env:LOCALAPPDATA\Programs\RPA-SRP",
    [string[]]$PastasAtalho = @([Environment]::GetFolderPath("Desktop"), [Environment]::GetFolderPath("Programs")),
    [switch]$SemAtalhos,
    [int]$Esperar = 0,   # segundos tentando trocar o exe enquanto o app que pediu a atualização fecha
    [switch]$Abrir,      # abre o app no fim (inclusive se a atualização falhar, para não deixar o usuário sem ele)
    [string]$Log = ""
)
$ErrorActionPreference = "Stop"
$origem = $PSScriptRoot
if ($Log) { Start-Transcript -Path $Log -Append | Out-Null }
try {
    if (-not (Test-Path "$origem\RPA-SRP.exe")) { throw "RPA-SRP.exe não encontrado em $origem. Extraia o zip inteiro antes de instalar." }
    New-Item -ItemType Directory -Force $Destino, "$Destino\planilhas" | Out-Null
    $falha = "Não consegui substituir o RPA-SRP.exe: feche o Robô SRP e rode o instalador de novo."
    # Espera o app fechar ANTES de mexer em qualquer coisa: o exe aberto não deixa ser aberto para escrita.
    $prazo = (Get-Date).AddSeconds($Esperar)
    while (Test-Path "$Destino\RPA-SRP.exe") {
        try {
            [IO.File]::Open("$Destino\RPA-SRP.exe", "Open", "ReadWrite", "None").Close()
            break
        } catch {
            if ((Get-Date) -ge $prazo) { throw $falha }
            Start-Sleep -Milliseconds 500
        }
    }
    # A planilha do usuário não é sobrescrita: o modelo só entra onde ainda não existe.
    $planilhas = @()
    foreach ($modelo in @(Get-ChildItem "$origem\planilhas\BASE PADRAO*.xlsx" -ErrorAction SilentlyContinue)) {
        $alvo = Join-Path "$Destino\planilhas" $modelo.Name
        if (-not (Test-Path $alvo)) {
            Copy-Item $modelo.FullName $alvo
            $planilhas += $alvo
        }
    }
    # Tesseract: copia inteiro para um lado e só então troca de nome; falha no meio deixa o antigo no lugar.
    $novo = "$Destino\tesseract.novo"
    $velho = "$Destino\tesseract.velho"
    foreach ($sobra in $novo, $velho) { if (Test-Path $sobra) { Remove-Item $sobra -Recurse -Force } }
    Copy-Item "$origem\tesseract" $novo -Recurse
    if (Test-Path "$Destino\tesseract") { Rename-Item "$Destino\tesseract" "tesseract.velho" }
    try {
        Rename-Item $novo "tesseract"
    } catch {
        if (Test-Path $velho) { Rename-Item $velho "tesseract" }
        throw
    }
    if (Test-Path $velho) { Remove-Item $velho -Recurse -Force -ErrorAction SilentlyContinue }
    # O exe por último, também por um temporário.
    Copy-Item "$origem\RPA-SRP.exe" "$Destino\RPA-SRP.exe.novo" -Force
    while ($true) {
        try {
            Move-Item "$Destino\RPA-SRP.exe.novo" "$Destino\RPA-SRP.exe" -Force
            break
        } catch {
            if ((Get-Date) -ge $prazo) { throw $falha }
            Start-Sleep -Milliseconds 500
        }
    }
    # O zip baixado vem com a marca "da internet", que passa para o que é extraído e copiado; com ela o
    # SmartScreen mostra a tela azul ao abrir o exe instalado. O usuário já escolheu instalar: tira a marca
    # só do que este script instalou (o mesmo que "Desbloquear" nas Propriedades do arquivo).
    try {
        @(Get-Item "$Destino\RPA-SRP.exe") + @(Get-ChildItem "$Destino\tesseract" -Recurse -File) +
            @($planilhas | Get-Item) | Unblock-File
    } catch {
        Write-Host "Aviso: não consegui desbloquear os arquivos ($($_.Exception.Message)). Se o Windows avisar ao abrir, clique em 'Mais informações' e 'Executar assim mesmo'."
    }

    if (-not $SemAtalhos) {
        $shell = New-Object -ComObject WScript.Shell
        foreach ($pasta in $PastasAtalho) {
            if (-not $pasta) { continue }
            New-Item -ItemType Directory -Force $pasta | Out-Null
            $atalho = $shell.CreateShortcut((Join-Path $pasta "Robô SRP.lnk"))
            $atalho.TargetPath = "$Destino\RPA-SRP.exe"
            $atalho.WorkingDirectory = $Destino
            $atalho.IconLocation = "$Destino\RPA-SRP.exe,0"
            $atalho.Description = "Preenche o SRP a partir de uma planilha"
            $atalho.Save()
        }
        Write-Host "Atalho criado na área de trabalho e no menu Iniciar."
    }
    Write-Host "Robô SRP instalado em $Destino"
} finally {
    if ($Abrir -and (Test-Path "$Destino\RPA-SRP.exe")) {
        # Herdado do app antigo (exe do PyInstaller): sem limpar, o exe novo procura o python314.dll na pasta _MEI do antigo, que ja foi apagada.
        @(Get-ChildItem Env: | Where-Object { $_.Name -like "_PYI_*" -or $_.Name -like "_MEIPASS*" }) | ForEach-Object { Remove-Item "Env:$($_.Name)" }
        $env:PYINSTALLER_RESET_ENVIRONMENT = "1"
        Start-Process "$Destino\RPA-SRP.exe" -WorkingDirectory $Destino
    }
    if ($Log) { Stop-Transcript | Out-Null }
}
