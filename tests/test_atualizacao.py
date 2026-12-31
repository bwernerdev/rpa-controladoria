"""Autoatualizacao: comparacao de versoes, leitura do release (API simulada) e download com conferencia do SHA-256."""
import hashlib
import io
import json
import pathlib
import shutil
import tempfile
import unittest
import zipfile
from unittest import mock

from simulador import core


def resposta_api(dados):
    contexto = mock.MagicMock()
    contexto.__enter__.return_value = io.BytesIO(json.dumps(dados).encode("utf-8"))
    return contexto


RELEASE = {"tag_name": "v1.10.0", "body": "### Novidades\n- algo",
           "assets": [{"name": "RPA-SRP-v1.10.0.zip", "size": 10, "digest": "sha256:abc",
                       "browser_download_url": "https://exemplo/RPA-SRP-v1.10.0.zip"}]}


class Versoes(unittest.TestCase):
    def test_compara_numericamente(self):
        self.assertGreater(core.versao_tupla("v1.10.0"), core.versao_tupla("1.9.3"))
        self.assertEqual(core.versao_tupla("1.8.0"), (1, 8, 0))
        self.assertEqual(core.versao_tupla("lixo"), (0,))


class Buscar(unittest.TestCase):
    def buscar(self, dados, atual="1.9.0"):
        with mock.patch("urllib.request.urlopen", return_value=resposta_api(dados)):
            return core.buscar_atualizacao(atual)

    def test_versao_nova(self):
        info = self.buscar(RELEASE)
        self.assertEqual((info["versao"], info["sha256"], info["url"]), ("1.10.0", "abc", "https://exemplo/RPA-SRP-v1.10.0.zip"))

    def test_mesma_versao_ou_sem_zip(self):
        self.assertIsNone(self.buscar(RELEASE, atual="1.10.0"))
        self.assertIsNone(self.buscar({**RELEASE, "assets": []}))

    def test_sem_internet_nao_levanta_erro(self):
        with (
            mock.patch("urllib.request.urlopen", side_effect=OSError("sem rede")),
            mock.patch.object(core, "_consulta_windows", side_effect=OSError("proxy fora")),
        ):
            info, texto = core.verificar_atualizacao("1.0.0")
        self.assertIsNone(info)
        self.assertIn("sem rede", texto)
        self.assertIn("proxy fora", texto)

    def test_direto_barrado_vai_pelo_proxy_do_windows(self):
        """Rede com PAC: o urllib nao ve o proxy e e barrado; o WinINet usa o proxy do Windows."""
        with (
            mock.patch("urllib.request.urlopen", side_effect=OSError("barrado")),
            mock.patch.object(core, "_consulta_windows", return_value=RELEASE) as ps,
        ):
            info, texto = core.verificar_atualizacao("1.9.0")
        ps.assert_called_once()
        self.assertEqual((info["versao"], info["proxy"]), ("1.10.0", True))
        self.assertIn("proxy do Windows", texto)

    def test_texto_sem_versao_nova(self):
        with mock.patch("urllib.request.urlopen", return_value=resposta_api(RELEASE)):
            info, texto = core.verificar_atualizacao("1.10.0")
        self.assertIsNone(info)
        self.assertIn("mais nova", texto)

    def test_registra_no_log(self):
        pasta = pathlib.Path(tempfile.mkdtemp())
        with mock.patch.object(core, "pasta_logs", return_value=pasta):
            core.registrar_atualizacao("Atualizacoes: teste")
        self.assertIn("Atualizacoes: teste", (pasta / "atualizacao.log").read_text(encoding="utf-8"))


class Baixar(unittest.TestCase):
    def pacote(self):
        pasta = pathlib.Path(tempfile.mkdtemp())
        arquivo = pasta / "pacote.zip"
        with zipfile.ZipFile(arquivo, "w") as z:
            z.writestr("RPA-SRP.exe", b"exe")
            z.writestr("tesseract/tesseract.exe", b"t")
        return arquivo, hashlib.sha256(arquivo.read_bytes()).hexdigest()

    def test_baixa_confere_e_extrai(self):
        arquivo, soma = self.pacote()
        passos = []
        destino = core.baixar_atualizacao({"url": arquivo.as_uri(), "sha256": soma, "tamanho": arquivo.stat().st_size},
                                          lambda feito, total: passos.append((feito, total)))
        self.assertTrue((destino / "RPA-SRP.exe").exists() and (destino / "tesseract" / "tesseract.exe").exists())
        self.assertEqual(passos[-1][0], arquivo.stat().st_size)

    def test_download_pelo_proxy_do_windows(self):
        """Consulta que so passou pelo proxy: baixa pelo WinINet e confere o SHA-256 do mesmo jeito."""
        origem, soma = self.pacote()

        def falso(url, arquivo, total, progresso):
            arquivo.write_bytes(origem.read_bytes())
        with (
            mock.patch.object(core, "_baixar_windows", side_effect=falso) as ps,
            mock.patch("urllib.request.urlopen", side_effect=AssertionError("nao devia ir direto")),
        ):
            destino = core.baixar_atualizacao({"url": "https://exemplo/x.zip", "sha256": soma, "tamanho": None,
                                               "proxy": True})
        ps.assert_called_once()
        self.assertTrue((destino / "RPA-SRP.exe").exists())

    def test_download_direto_barrado_tenta_o_proxy(self):
        origem, soma = self.pacote()
        with (
            mock.patch.object(core, "_baixar_windows",
                              side_effect=lambda url, arquivo, *_: arquivo.write_bytes(origem.read_bytes())) as ps,
            mock.patch("urllib.request.urlopen", side_effect=OSError("barrado")),
        ):
            core.baixar_atualizacao({"url": "https://exemplo/x.zip", "sha256": soma, "tamanho": None})
        ps.assert_called_once()

    def test_sha256_diferente_cancela(self):
        arquivo, _ = self.pacote()
        with self.assertRaises(ValueError):
            core.baixar_atualizacao({"url": arquivo.as_uri(), "sha256": "0" * 64, "tamanho": None})

    def test_sem_sha256_publicado_nao_baixa(self):
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("nao devia baixar")), \
                self.assertRaisesRegex(ValueError, "SHA-256"):
            core.baixar_atualizacao({"url": "https://exemplo/x.zip", "sha256": None, "tamanho": None})

    def test_falha_apaga_a_pasta_temporaria(self):
        arquivo, _ = self.pacote()
        with tempfile.TemporaryDirectory() as base:
            pasta = pathlib.Path(base) / "rpa-srp-teste"
            pasta.mkdir()
            with mock.patch.object(core.tempfile, "mkdtemp", return_value=str(pasta)), self.assertRaises(ValueError):
                core.baixar_atualizacao({"url": arquivo.as_uri(), "sha256": "0" * 64, "tamanho": None})
            self.assertFalse(pasta.exists())


class Instancia(unittest.TestCase):
    """Duas janelas atualizando juntas rodavam dois instaladores (30/12/2026)."""

    def test_outra_janela_aberta_nao_instala(self):
        with mock.patch.object(core, "NOME_INSTANCIA", "RPA-SRP-teste"), mock.patch.object(core, "_INSTANCIA", None):
            core.marcar_instancia()
            self.assertFalse(core.outra_instancia_aberta())  # o proprio mutex nao conta
            k = core._kernel32()
            outra = k.CreateMutexW(None, False, "RPA-SRP-teste")
            try:
                with mock.patch.object(core.subprocess, "Popen") as popen, \
                        self.assertRaisesRegex(RuntimeError, "outra janela"):
                    core.aplicar_atualizacao("pacote", "destino")
                popen.assert_not_called()
            finally:
                k.CloseHandle(outra)
                k.CloseHandle(core._INSTANCIA)


class Trocar(unittest.TestCase):
    def setUp(self):
        base = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base, True)
        self.pacote, self.destino = base / "rpa-srp-x" / "pacote", base / "app"
        for pasta, texto in ((self.pacote, "novo"), (self.destino, "velho")):
            (pasta / "tesseract").mkdir(parents=True)
            (pasta / "planilhas").mkdir()
            for nome in ("RPA-SRP.exe", "tesseract/tesseract.exe", "planilhas/BASE PADRAO.xlsx"):
                (pasta / nome).write_text(texto)
        for alvo, valor in (("outra_instancia_aberta", False), ("registrar_atualizacao", None)):
            troca = mock.patch.object(core, alvo, return_value=valor)
            troca.start()
            self.addCleanup(troca.stop)

    def conteudo(self):
        nomes = ("RPA-SRP.exe", "tesseract/tesseract.exe", "planilhas/BASE PADRAO.xlsx")
        return [(self.destino / n).read_text() for n in nomes]

    def test_troca_abre_o_novo_e_mantem_a_planilha(self):
        with mock.patch.object(core.subprocess, "Popen") as popen:
            popen.return_value.wait.side_effect = core.subprocess.TimeoutExpired("exe", 5)
            core.aplicar_atualizacao(self.pacote, self.destino)
        self.assertEqual(self.conteudo(), ["novo", "novo", "velho"])
        self.assertEqual(popen.call_args[0][0], [str(self.destino / "RPA-SRP.exe")])
        self.assertFalse(self.pacote.parent.exists())
        core.limpar_sobras(self.destino)
        self.assertEqual(sorted(p.name for p in self.destino.iterdir()), ["RPA-SRP.exe", "planilhas", "tesseract"])

    def test_nao_abriu_volta_tudo(self):
        with mock.patch.object(core.subprocess, "Popen", side_effect=OSError("em uso")), \
                mock.patch.object(core.time, "sleep"), self.assertRaises(OSError):
            core.aplicar_atualizacao(self.pacote, self.destino)
        self.assertEqual(self.conteudo(), ["velho", "velho", "velho"])

    def test_instala_do_zero_sem_apagar_a_pasta_extraida(self):
        shutil.rmtree(self.destino)
        with mock.patch.object(core.subprocess, "Popen") as popen, \
                mock.patch.object(core.tempfile, "gettempdir", return_value=str(self.destino)):
            popen.return_value.wait.side_effect = core.subprocess.TimeoutExpired("exe", 5)
            core.aplicar_atualizacao(self.pacote, self.destino)
        self.assertEqual(self.conteudo(), ["novo", "novo", "novo"])
        self.assertTrue(self.pacote.exists())

    def test_so_oferece_instalar_fora_da_instalacao(self):
        with mock.patch.object(core, "pasta_instalacao", return_value=self.destino):
            self.assertFalse(core.pode_instalar(self.destino))
            self.assertFalse(core.pode_instalar(self.destino.parent))
            (self.pacote / "tesseract" / "tesseract.exe").write_text("t")
            self.assertTrue(core.pode_instalar(self.pacote))

    def test_cria_o_atalho(self):
        core.criar_atalhos(self.destino, [self.destino])
        self.assertTrue((self.destino / "Robô SRP.lnk").exists())

    def test_novo_fecha_logo_volta_tudo(self):
        with mock.patch.object(core.subprocess, "Popen"), self.assertRaisesRegex(OSError, "fechou logo"):
            core.aplicar_atualizacao(self.pacote, self.destino)
        self.assertEqual(self.conteudo(), ["velho", "velho", "velho"])

    def test_antivirus_leva_o_exe_novo_volta_tudo(self):
        def removido(*_, **__):
            (self.destino / "RPA-SRP.exe").unlink(missing_ok=True)
            raise OSError("removido")
        with mock.patch.object(core.subprocess, "Popen", side_effect=removido), \
                mock.patch.object(core.time, "sleep"), self.assertRaises(OSError):
            core.aplicar_atualizacao(self.pacote, self.destino)
        self.assertEqual(self.conteudo(), ["velho", "velho", "velho"])

    def test_cada_renomear_que_falha_volta_tudo(self):
        real = core.os.rename
        for falha in range(1, 5):
            chamadas = []

            def renomear(de, para, falha=falha, chamadas=chamadas):
                chamadas.append(de)
                if len(chamadas) == falha:
                    raise OSError("travado")
                real(de, para)
            with self.subTest(falha=falha), mock.patch.object(core.os, "rename", side_effect=renomear), \
                    mock.patch.object(core.subprocess, "Popen") as popen:
                with self.assertRaises(OSError):
                    core.aplicar_atualizacao(self.pacote, self.destino)
                popen.assert_not_called()
                self.assertEqual(self.conteudo(), ["velho", "velho", "velho"])


if __name__ == "__main__":
    unittest.main()
