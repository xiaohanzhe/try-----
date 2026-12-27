# -*- coding: utf-8 -*-
u"""probe223.py —— 第223轮取证探针：208 探活降级的前后耗时对照（不联网，只连本机回环）。

跑法::

  C:\\Python311\\python.exe code-quality-audit\\第223轮-遗留bug修复\\_tools\\probe223.py
"""
import os
import socket
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'ralsei_pet'))

from modules import api_client as A                     # noqa: E402

_s = socket.socket()
_s.bind(('127.0.0.1', 0))
_closed_port = _s.getsockname()[1]
_s.close()

_cli = A.HTTPLocalAI({'enabled': True, 'base_url': 'http://127.0.0.1:%d' % _closed_port,
                       'model': 'm', 'timeout': 2, 'max_retries': 3, 'retry_delay': 5.0})
_t0 = time.time()
_r = _cli.chat('hi')
_t1 = time.time()
print('chat()  closed port -> %r  elapsed=%.2fs' % (_r, _t1 - _t0))

_cli2 = A.HTTPLocalAI({'enabled': True, 'base_url': 'http://127.0.0.1:%d' % _closed_port,
                        'model': 'm', 'timeout': 2, 'max_retries': 3, 'retry_delay': 5.0})
_t0 = time.time()
_r2 = _cli2.chat_stream('hi', on_delta=lambda p: None)
_t1 = time.time()
print('chat_stream() closed port -> %r  elapsed=%.2fs' % (_r2, _t1 - _t0))

_srv = socket.socket()
_srv.bind(('127.0.0.1', 0))
_srv.listen(8)
_open_port = _srv.getsockname()[1]
_cli3 = A.HTTPLocalAI({'enabled': True, 'base_url': 'http://127.0.0.1:%d' % _open_port,
                        'model': 'm', 'timeout': 2, 'max_retries': 0})
print('probe() open port -> %r' % (_cli3.probe(),))
_srv.close()
