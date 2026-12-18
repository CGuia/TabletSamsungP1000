import pathlib
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "controle"))
import controle


class TestImagemTela(unittest.TestCase):
    def test_girar(self):
        # matriz 2x3:
        # 1 2
        # 3 4
        # 5 6
        valores = [1, 2, 3, 4, 5, 6]
        rot, l, a = controle.girar(valores, 2, 3, 1)
        self.assertEqual((l, a), (3, 2))
        self.assertEqual(rot, [2, 4, 6, 1, 3, 5])
        rot4, l4, a4 = controle.girar(valores, 2, 3, 4)
        self.assertEqual((rot4, l4, a4), (valores, 2, 3))

    def test_cores_da_tela_16bits(self):
        # pixel 0: vermelho puro (R=31 -> 0xF800), pixel 1: azul puro (B=31 -> 0x001F)
        pontos = struct.pack("<2H", 0xF800, 0x001F)
        l, a, rgb = controle.cores_da_tela(2, 1, 16, ((11, 5), (5, 6), (0, 5)), pontos, giros=0)
        self.assertEqual((l, a), (2, 1))
        self.assertEqual(bytes(rgb), bytes([255, 0, 0, 0, 0, 255]))

    def test_cores_da_tela_invalido(self):
        with self.assertRaises(controle.Falha):
            controle.cores_da_tela(2, 2, 24, ((16, 8), (8, 8), (0, 8)), b"\x00" * 12)

    def test_reduzir(self):
        # 2x2 pixels: (10,20,30), (30,40,50), (50,60,70), (70,80,90) -> média (40,50,60)
        rgb = bytearray([10, 20, 30, 30, 40, 50, 50, 60, 70, 70, 80, 90])
        l, a, out = controle.reduzir(2, 2, rgb, 2)
        self.assertEqual((l, a), (1, 1))
        self.assertEqual(bytes(out), bytes([40, 50, 60]))


class TestLimparCapturas(unittest.TestCase):
    def test_mantem_apenas_ultimas(self):
        with tempfile.TemporaryDirectory() as tmp:
            pasta = pathlib.Path(tmp)
            for i in range(5):
                (pasta / f"tela-20261218-00000{i}.png").write_bytes(b"x")
            controle.limpar_capturas(pasta, limite=3)
            restantes = sorted(p.name for p in pasta.glob("tela-*.png"))
            self.assertEqual(restantes, [
                "tela-20261218-000002.png",
                "tela-20261218-000003.png",
                "tela-20261218-000004.png",
            ])


if __name__ == "__main__":
    unittest.main()
