#!/usr/bin/env python3
"""Composite matched scan/estimate renders and create colored ghost overlays."""
from pathlib import Path
import argparse
import numpy as np
from PIL import Image

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--input",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--background",default="#59616c")
    a=p.parse_args()
    a.output.mkdir(parents=True,exist_ok=True)
    bg=np.asarray(tuple(int(a.background[i:i+2],16) for i in (1,3,5)),dtype=np.float32)
    poses=["front","back","side","perspective","overhead_front","overhead_front_right"]
    for pose in poses:
        scan_path=a.input/f"{pose}_01_scanned.png"
        est_path=a.input/f"{pose}_02_estimated.png"
        if not scan_path.exists() or not est_path.exists():
            raise FileNotFoundError(f"Missing matched render for pose {pose}")
        scan=np.asarray(Image.open(scan_path).convert("RGBA"),dtype=np.float32)/255
        est=np.asarray(Image.open(est_path).convert("RGBA"),dtype=np.float32)/255
        sa=scan[:,:,3:4]; ea=est[:,:,3:4]
        # Opaque comparison tiles preserve the original image colours.
        for label,layer,alpha in (("scanned",scan,sa),("estimated",est,ea)):
            rgb=layer[:,:,:3]*alpha+bg.reshape(1,1,3)*(1-alpha)
            out=np.dstack((rgb,np.ones_like(alpha[:,:,0])))
            Image.fromarray(np.uint8(np.clip(out*255,0,255)),"RGBA").save(
                a.output/f"{pose}_01_{label}.png" if label=="scanned" else a.output/f"{pose}_02_{label}.png")
        # On overlapping pixels retain the real scan/estimate texture blend.
        # Silhouette-only pixels are colour coded so model shape differences show.
        sb=(sa[:,:,0]>0.02); eb=(ea[:,:,0]>0.02)
        only_s=sb & ~eb; only_e=eb & ~sb; both=sb & eb
        overlay=np.zeros_like(scan[:,:,:3])
        overlay[both]=0.5*scan[:,:,:3][both]+0.5*est[:,:,:3][both]
        overlay[only_s]=np.asarray((0.04,0.78,1.0),dtype=np.float32)
        overlay[only_e]=np.asarray((1.0,0.40,0.04),dtype=np.float32)
        alpha=np.maximum(sa,ea)
        rgb=overlay*alpha+bg.reshape(1,1,3)*(1-alpha)
        out=np.dstack((rgb,np.ones_like(alpha[:,:,0])))
        Image.fromarray(np.uint8(np.clip(out*255,0,255)),"RGBA").save(
            a.output/f"{pose}_03_overlay.png")
    print("OVERLAY_COMPOSITES_OK",len(poses),"matched poses",len(list(a.output.glob("*.png"))),"images")
if __name__=="__main__":
    main()
