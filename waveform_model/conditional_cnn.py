"""
条件 CNN：(temperature, frequency) → 归一化半波形状
物理约束：单调递增 + cumsum 输出 + 波谷高导数 + 波峰低导数
"""
import json, os, sys, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import numpy as np
import torch, torch.nn as nn, torch.optim as optim
from torch.utils.data import DataLoader, TensorDataset
import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt

# ========== 加载 ==========
with open(os.path.join(ROOT, 'config', 'halfwave_dataset.json'), 'r') as f:
    raw_data = json.load(f)

N_grid = 200
X_cond, Y_shape, Y_peak, Y_valley = [], [], [], []
for s in raw_data:
    hw = np.array(s['halfwave'], dtype=np.float32)
    v, p = float(s['valley']), float(s['peak'])
    hw_n = np.maximum.accumulate(np.clip((hw - v) / (p - v + 1e-8), 0, 1))
    hw_n[-1] = 1.0
    X_cond.append([s['temp'], s['freq'] / 1000.0])
    Y_shape.append(hw_n)
    Y_peak.append(p); Y_valley.append(v)

X_cond = np.array(X_cond, dtype=np.float32)
Y_shape = np.array(Y_shape, dtype=np.float32)
X_mean = X_cond.mean(axis=0); X_std = X_cond.std(axis=0) + 1e-8
X_norm = (X_cond - X_mean) / X_std
print(f"样本: {len(X_cond)} | T: {X_cond[:,0].min():.0f}-{X_cond[:,0].max():.0f}C | f: {X_cond[:,1].min():.1f}-{X_cond[:,1].max():.1f}kHz")

# ========== 模型 ==========
device = torch.device('cuda')
print(f"GPU: {torch.cuda.get_device_name(0)}")

class CondCNN(nn.Module):
    def __init__(self, n=200):
        super().__init__()
        self.n = n
        self.cond_emb = nn.Sequential(nn.Linear(2,32), nn.ReLU(), nn.Linear(32,64), nn.ReLU())
        
        # FiLM generators
        self.fg = nn.ModuleList([nn.Linear(64,16), nn.Linear(64,32), nn.Linear(64,64)])
        self.fb = nn.ModuleList([nn.Linear(64,16), nn.Linear(64,32), nn.Linear(64,64)])
        
        # Encoder
        self.e1 = nn.Sequential(nn.Conv1d(2,16,9,padding=4), nn.BatchNorm1d(16), nn.ReLU(), nn.MaxPool1d(2))
        self.e2 = nn.Sequential(nn.Conv1d(16,32,7,padding=3), nn.BatchNorm1d(32), nn.ReLU(), nn.MaxPool1d(2))
        self.e3 = nn.Sequential(nn.Conv1d(32,64,5,padding=2), nn.BatchNorm1d(64), nn.ReLU(), nn.MaxPool1d(2))
        self.e4 = nn.Sequential(nn.Conv1d(64,64,3,padding=1), nn.BatchNorm1d(64), nn.ReLU())
        
        self.bc = nn.Sequential(nn.Linear(64, 64*25), nn.ReLU())
        
        self.d1 = nn.Sequential(nn.Upsample(scale_factor=2,mode='linear'),
                                nn.Conv1d(128,32,5,padding=2), nn.BatchNorm1d(32), nn.ReLU())
        self.d2 = nn.Sequential(nn.Upsample(scale_factor=2,mode='linear'),
                                nn.Conv1d(32,16,7,padding=3), nn.BatchNorm1d(16), nn.ReLU())
        self.d3 = nn.Sequential(nn.Upsample(scale_factor=2,mode='linear'),
                                nn.Conv1d(16,8,9,padding=4), nn.BatchNorm1d(8), nn.ReLU())
        self.out = nn.Sequential(nn.Conv1d(8,1,1), nn.Softplus())
    
    def forward(self, cond):
        B = cond.size(0)
        c = self.cond_emb(cond)
        pos = torch.linspace(0, np.pi, self.n, device=cond.device)
        pe = torch.stack([torch.sin(pos), torch.cos(pos)]).unsqueeze(0).expand(B,-1,-1)
        
        def film(x, i):
            g = self.fg[i](c).unsqueeze(-1) + 1
            b = self.fb[i](c).unsqueeze(-1)
            return x * g + b
        
        e1 = self.e1[0](pe); e1 = self.e1[1](film(e1,0)); e1 = self.e1[2](e1); e1 = self.e1[3](e1)
        e2 = self.e2[0](e1); e2 = self.e2[1](film(e2,1)); e2 = self.e2[2](e2); e2 = self.e2[3](e2)
        e3 = self.e3[0](e2); e3 = self.e3[1](film(e3,2)); e3 = self.e3[2](e3); e3 = self.e3[3](e3)
        e4 = self.e4(e3)
        
        cs = self.bc(c).view(B,64,25)
        b = torch.cat([e4, cs], 1)
        
        d1 = self.d1(b); d2 = self.d2(d1); d3 = self.d3(d2)
        delta = self.out(d3).squeeze(1)
        hw = torch.cumsum(delta, dim=1)
        hw = hw / (hw[:,-1:] + 1e-8)
        return hw

model = CondCNN(n=N_grid).to(device)
print(f"参数: {sum(p.numel() for p in model.parameters()):,}")

# ========== 训练 ==========
X_t = torch.tensor(X_norm, dtype=torch.float32).to(device)
Y_t = torch.tensor(Y_shape, dtype=torch.float32).to(device)
loader = DataLoader(TensorDataset(X_t, Y_t), batch_size=8, shuffle=True)

opt = optim.AdamW(model.parameters(), lr=3e-3, weight_decay=1e-5)
sch = optim.lr_scheduler.CosineAnnealingLR(opt, T_max=3000, eta_min=1e-6)
mse = nn.MSELoss()
best = float('inf'); t0 = time.time()

for ep in range(3000):
    model.train(); tl = 0.0
    for bx, by in loader:
        opt.zero_grad()
        pred = model(bx)
        l_mse = mse(pred, by)
        d2 = pred[:,2:]-2*pred[:,1:-1]+pred[:,:-2]
        l_smooth = 0.01 * (d2**2).mean()
        der = pred[:,1:]-pred[:,:-1]
        l_deriv = -0.0005 * der[:,:N_grid//5].mean()
        (l_mse + l_smooth + l_deriv).backward()
        opt.step()
        tl += l_mse.item() * bx.size(0)
    tl /= len(X_t); sch.step()
    if tl < best: best = tl
    
    if (ep+1) % 300 == 0:
        print(f"  {ep+1:4d} | MSE={tl:.6f} | best={best:.6f} | {time.time()-t0:.0f}s")

print(f"完成 | best={best:.6f} | {time.time()-t0:.0f}s")
torch.save(model.state_dict(), os.path.join(ROOT, 'config', 'conditional_cnn.pt'))
json.dump({'X_mean': X_mean.tolist(), 'X_std': X_std.tolist(), 'n_grid': N_grid},
          open(os.path.join(ROOT, 'config', 'conditional_cnn_meta.json'), 'w'))
print("Saved: conditional_cnn.pt + meta")

# ========== 可视化 ==========
model.eval()
fig, axes = plt.subplots(2, 3, figsize=(16, 10))
tests = [(30,2.0),(35,2.0),(40,2.0),(30,1.5),(30,2.5),(30,3.0)]
for ax, (T, fk) in zip(axes.flat, tests):
    c = torch.tensor([[(T-X_mean[0])/X_std[0], (fk-X_mean[1])/X_std[1]]], dtype=torch.float32).to(device)
    with torch.no_grad(): pred = model(c).squeeze().cpu().numpy()
    ax.plot(np.linspace(0,1,N_grid), pred, 'r-', lw=2, label=f'CNN')
    matched = [s for s in raw_data if abs(s['temp']-T)<2 and abs(s['freq']/1000-fk)<0.2]
    for s in matched[:3]:
        hw=np.array(s['halfwave']); v,p=s['valley'],s['peak']
        hn=np.maximum.accumulate(np.clip((hw-v)/(p-v+1e-8),0,1))
        ax.plot(np.linspace(0,1,N_grid), hn, 'gray', alpha=0.4, lw=0.5)
    ax.set_xlabel('Phase'); ax.set_ylabel('Norm SPL')
    ax.set_title(f'T={T}C f={fk}kHz'); ax.legend(fontsize=7); ax.grid(True,alpha=0.3)
plt.suptitle('Conditional CNN: Half-Wave by (T,f)', fontsize=14, fontweight='bold')
plt.tight_layout(); plt.savefig(os.path.join(ROOT, 'collect', 'conditional_cnn_result.png'), dpi=150, bbox_inches='tight')
plt.close()

with torch.no_grad(): ap = model(X_t).cpu().numpy()
print(f"全量 MAE: {np.mean(np.abs(ap-Y_shape)):.6f}")
print("Done.")
