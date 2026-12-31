# Gera build\dist\RPA-SRP.exe (arquivo unico, com tela de abertura, icone e versao). Rode na pasta RPA.
# O exe acha o Tesseract numa pasta tesseract ao lado dele (como no zip/instalacao); a raiz do projeto fica sem exe.
# Abertura medida (30/10/2026): ~4,6 s, quase tudo antes do Python comecar (verificacao do Windows/antivirus);
# o formato de pasta (--onedir) deu o mesmo tempo, por isso ficou o arquivo unico.
# Depois do exe, monta release\RPA-SRP-vX.Y.Z.zip (exe + tesseract\ + BASE PADRAO*.xlsx + instalar.cmd) para o GitHub Releases;
# o exe e o zip nao vao ao git. Antes de tudo roda o ruff e os testes (inclusive sem os modulos fora do exe).
$raiz = $PWD.Path
# Sem zip antigo desta versao: se uma checagem falhar, o publicar.ps1 nao acha o que publicar.
Remove-Item "$raiz\release\RPA-SRP-v*.zip" -Force -ErrorAction SilentlyContinue
foreach ($checagem in @("-m ruff check .", "-m unittest discover -s tests", "tests\sem_modulos_do_exe.py")) {
    & "$raiz\.venv\Scripts\python.exe" $checagem.Split(" ")
    if ($LASTEXITCODE -ne 0) { throw "Falhou: python $checagem (nada foi gerado)" }
}
& "$raiz\.venv\Scripts\python.exe" src\icone.py
& "$raiz\.venv\Scripts\python.exe" scripts\gerar_versao.py
& "$raiz\.venv\Scripts\python.exe" scripts\gerar_splash.py  # a tela de abertura mostra a versao: refeita a cada build
# Exe enxuto (v1.12.22, usuario 10/11/2026: exe grande; 26,3 -> 17,6 MB, abre ~0,6 s mais rapido): fora os modulos que o app nao usa. O PIL traz
# AVIF (7,9 MB), WebP, FreeType (o app nao escreve texto em imagem) e perfis de cor; setuptools/pydoc/unittest/doctest/
# pefile/lib2to3/xmlrpc entram so por dependencia de ferramentas. Sem --collect-all tkinterdnd2: o hook do proprio pacote
# ja leva so a pasta win-x64-tcl9 (o --collect-all levava as de todos os sistemas). tests\sem_modulos_do_exe.py roda a
# suite com estes modulos bloqueados: ao incluir um aqui, acrescente la tambem.
$excluir = "PIL._avif", "PIL.AvifImagePlugin", "PIL._webp", "PIL.WebPImagePlugin", "PIL._imagingft", "PIL._imagingcms",
           "PIL.ImageCms", "setuptools", "pydoc_data", "pydoc", "unittest", "doctest", "pefile", "lib2to3", "xmlrpc", "darkdetect" |
           ForEach-Object { "--exclude-module"; $_ }
# win32timezone: o pywin32 importa na hora de ler uma data pelo COM (DATA EMISSAO na copia para a "Lancados") e o
# PyInstaller nao o acha sozinho; sem ele o exe nao pintava a planilha com formula (24/11/2026, "No module named").
& "$raiz\.venv\Scripts\python.exe" -m PyInstaller --noconfirm --onefile --windowed --name RPA-SRP --paths src @excluir --hidden-import win32timezone --splash "$raiz\build\splash.png" --icon "$raiz\assets\icone.ico" --version-file "$raiz\build\version.txt" --distpath "$raiz\build\dist" --workpath build --specpath build src\gui.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller falhou" }
$ErrorActionPreference = "Stop"  # so depois do PyInstaller: no PowerShell 5.1 o INFO dele no stderr vira erro

$versao = & "$raiz\.venv\Scripts\python.exe" -c "import sys; sys.path.insert(0, 'src'); from versao import VERSAO; print(VERSAO)"
$pacote = "$raiz\build\pacote"
if (Test-Path $pacote) { Remove-Item $pacote -Recurse -Force }
New-Item -ItemType Directory -Force "$pacote\planilhas", "$raiz\release" | Out-Null
Copy-Item "$raiz\build\dist\RPA-SRP.exe" $pacote
Copy-Item "$raiz\vendor\tesseract" "$pacote\tesseract" -Recurse
Copy-Item "$raiz\planilhas\BASE PADRAO*.xlsx" "$pacote\planilhas"  # SNAC0234 e SNAC0236
# instalar.ps1 fica no zip: as versoes ate a v1.18.0 recusam o pacote sem ele
Copy-Item "$raiz\scripts\instalar.cmd", "$raiz\scripts\instalar.ps1" $pacote
$zip = "$raiz\release\RPA-SRP-v$versao"
# so a versao atual fica na pasta (os zips anteriores saem no comeco): as antigas estao no GitHub Releases
# shutil em vez de Compress-Archive: o do PowerShell 5.1 grava caminhos com "\" (outros descompactadores reclamam)
& "$raiz\.venv\Scripts\python.exe" -c "import shutil, sys; shutil.make_archive(sys.argv[1], 'zip', sys.argv[2])" $zip $pacote
Write-Host "Pacote: $zip.zip"
