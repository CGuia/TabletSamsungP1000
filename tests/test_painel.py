import http.client
import pathlib
import sqlite3
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "painel"))
import painel


class TestTensaoECarga(unittest.TestCase):
    def test_ler_tensao_e_texto(self):
        self.assertEqual(painel.ler_tensao("3730 375"), (3.73, 37.5))
        self.assertEqual(painel.tensao_texto("3730 375"), "3,73 V · 37,5 °C")
        self.assertEqual(painel.ler_tensao("4100 -50"), (4.1, -5.0))
        self.assertIsNone(painel.ler_tensao("0 300"))
        self.assertEqual(painel.tensao_texto("invalido"), "")

    def test_carga_quente_e_tendencia(self):
        c = painel.Carga()
        c.anotar("50", "1 2", "3700 350")
        c.tensoes = [(0.0, 3.70), (30.0, 3.72), (60.0, 3.75)]
        c.anotar("51", "1 2", "3750 450")
        r = c.resumo()
        self.assertEqual(r["nivel"], 51)
        self.assertEqual(r["texto"], "Carregando")
        self.assertTrue(r["ligado"])
        self.assertTrue(r["quente"])
        self.assertEqual(r["temp"], 45.0)
        self.assertEqual(r["tendencia_v"], 1)
        self.assertEqual(r["volts_hist"], [3.7, 3.72, 3.75, 3.75])

    def test_carga_perdendo_na_tomada(self):
        c = painel.Carga()
        c.anotar("60", "1 3", "3800 320")
        c.anotar("59", "1 3", "3760 320")
        r = c.resumo()
        self.assertEqual(r["texto"], "Na tomada")
        self.assertEqual(r["detalhe"], "perdendo carga mesmo assim")


class TestCanalTablet(unittest.TestCase):
    def test_enviar_esperar_e_substituicao(self):
        canal = painel.CanalTablet()
        self.assertIsNone(canal.enviar("painel", ""))  # offline
        canal.visto = 1e12  # força online para o teste sem espera
        cmd_id = canal.enviar("fuso", "America/Fortaleza")
        self.assertEqual(cmd_id, 1)
        cmd = canal.esperar("80", "", instancia=2, energia="1 2", tensao="4000 300")
        self.assertEqual(cmd, {"id": 1, "acao": "fuso", "valor": "America/Fortaleza"})
        self.assertIsNone(canal.esperar("80", "", instancia=1))
        canal.esperar("80", "1 Pronto.", instancia=2)
        self.assertEqual(canal.estado(1)["resultado"], "Pronto.")


class TestSistemaEAvisos(unittest.TestCase):
    def test_uso_cpu(self):
        self.assertEqual(painel.uso_cpu((100, 200), (150, 300)), 50)
        self.assertEqual(painel.uso_cpu((100, 200), (100, 200)), 0)

    def test_avisos_lendo_sqlite_temporario(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = pathlib.Path(tmp) / "wpn.db"
            con = sqlite3.connect(db)
            con.execute("CREATE TABLE NotificationHandler (RecordId INTEGER PRIMARY KEY, PrimaryId TEXT)")
            con.execute(
                "CREATE TABLE Notification (HandlerId INTEGER, Type TEXT, Payload TEXT, ArrivalTime INTEGER)"
            )
            con.execute("INSERT INTO NotificationHandler VALUES (1, 'Google.Antigravity.App')")
            con.execute("INSERT INTO NotificationHandler VALUES (2, 'Outro.App')")
            xml = "<toast><visual><binding><text>Titulo</text><text>Mensagem</text></binding></visual></toast>"
            con.execute("INSERT INTO Notification VALUES (1, 'toast', ?, 133000000000000000)", (xml,))
            con.execute("INSERT INTO Notification VALUES (2, 'toast', ?, 133000000000000000)", (xml,))
            con.commit()
            con.close()

            lista = painel.avisos(banco=db)
            self.assertEqual(len(lista), 1)
            self.assertEqual(lista[0]["app"], "Antigravity")
            self.assertEqual(lista[0]["texto"], "Titulo - Mensagem")


class TestCapturaHTTP(unittest.TestCase):
    def test_content_length_invalido_e_descarte_apos_leitura(self):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), painel.Painel)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        porta = srv.server_address[1]
        chave = painel.ler_chave()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", porta, timeout=5)
            conn.request("POST", "/ajudante/captura", body=b"abc",
                         headers={"X-Painel": "1", "X-Chave": chave, "Content-Length": "abc"})
            self.assertEqual(conn.getresponse().status, 400)
            conn.close()

            conn = http.client.HTTPConnection("127.0.0.1", porta, timeout=5)
            conn.request("POST", "/ajudante/captura", body=b"gzdata",
                         headers={"X-Painel": "1", "X-Chave": chave, "Content-Length": "6"})
            self.assertEqual(conn.getresponse().status, 200)
            conn.close()

            conn = http.client.HTTPConnection("127.0.0.1", porta, timeout=5)
            conn.request("GET", "/ajudante/captura")
            r1 = conn.getresponse()
            self.assertEqual(r1.status, 200)
            self.assertEqual(r1.read(), b"gzdata")
            conn.close()

            conn = http.client.HTTPConnection("127.0.0.1", porta, timeout=5)
            conn.request("GET", "/ajudante/captura")
            self.assertEqual(conn.getresponse().status, 404)
            conn.close()
        finally:
            with painel.canais["ajudante"].aviso:
                painel.canais["ajudante"].captura = None
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
